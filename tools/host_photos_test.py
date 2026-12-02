#!/usr/bin/env python3
"""host_photos_test.py — gal2-3's two-plane photo viewer, compiled verbatim on host gcc.

main/gallery/orb_photos.c is a state machine glued to glass, LVGL and a card worker —
none of which the sandbox has — but the machine itself (its gate order, its two-or-zero
pair discipline, its polled-swap bookkeeping, its orphan rule, its nudge clamp) is pure
C, so it is compiled HERE VERBATIM beside fakes that mirror the real seam signatures
(orb_photo_plane_request/poll/abandon, orb_photo_ready_row/count, orb_glass_alloc/free,
orb_sd_mounted/usb_owned, orb_app_want_room, orb_ui_screen, and the scripted
orb_photos_on_glass) and drive the shipped public API. What the suite pins, per
docs/specs/gal2-3-plane-service.md and gal2-design §3/§5/§13:

  * show()'s fixed gate order HIDDEN -> NOCARD -> RANGE -> NOROOM, and that a refusal
    posts nothing;
  * the pair is two-or-zero — a failed allocation frees its own half and a retry works;
  * a repeat show of the shown card re-points nothing and posts no job; a show while a
  * pull is in flight re-arms and the newest card wins;
  * planes swap ONLY on a polled OK — BUSY and ABANDON change nothing, FAIL logs the
    row's name and key (and the seam's why) and leaves the shown card and pair intact;
  * a glass loss abandons the job, deletes the image, and frees an orphaned pair at the
    FIRST poll answering FREE — not before, while the worker may still be writing; a
    loss with nothing in flight frees at once (no linger minute anywhere);
  * release() and unbind() leave zero glass bytes held, and the service never touches
    the card seam except to poll an in-flight slot;
  * ready()/count() answer precedence without a worker; nudge clamps each axis to
    [-2,2], stores off glass, survives swaps, and resets at release.

gal2-4 appends the SURFACE PINS (design §8): the shipped texts the compiled module cannot
reach — every imp_photo_* gates with PHOTO_GATE before it calls the service and releases
the planes on the refusal, the five s_binds sigs are the five orb.h declarations and the
frozen i()/i()/i(i)/i()/i(ii), orb.h and orb_photos.h state the same eight numbers, the
broker's photos revoke drops the pair (and its host stub is in place to prove it), the
README names the five calls, and `orbsdk.py binds` says binds.json is the firmware's own.
Those pins lint text, so their mutants are string edits of the texts they lint.

Run:  python3 tools/host_photos_test.py              (rc 0 = pass)
      python3 tools/host_photos_test.py --mutations  (proves the checks bite; rc 0 = all bite)
"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
GAL = os.path.join(ROOT, "main", "gallery")
SRC = os.path.join(GAL, "orb_photos.c")
HDR = os.path.join(GAL, "orb_photos.h")
CAP = 8                     # orb_app_wasm.h's ORB_APP_CAP == WASM_N_SLOTS
PAIR = 1302936              # 2 * 466*466*3: each plane's colour and its alpha (gal8)

# Fake headers shadowing the ESP/LVGL world, keyed by where they sit under the
# tmpdir (the module's ../ and same-dir quoted includes resolve inside it, so the
# module compiles unchanged). Signatures mirror the real headers they replace.
FAKES = {
    "esp_err.h": r"""
#pragma once
#include <stdint.h>
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_FAIL -1
#define ESP_ERR_NO_MEM 0x101
#define ESP_ERR_INVALID_ARG 0x102
void photos_logw(const char *tag, const char *fmt, ...);   /* harness captures the line */
#define ESP_LOGW(tag, fmt, ...) photos_logw(tag, fmt, __VA_ARGS__)
""",
    "lvgl.h": r"""
#pragma once
#include <stdint.h>
#include <stddef.h>
typedef int16_t lv_coord_t;
typedef uint16_t lv_color_t;                      /* LV_COLOR_DEPTH 16 */
typedef struct { uint32_t magic:8; uint32_t cf:8; uint32_t flags:16; uint32_t w:16;
                 uint32_t h:16; uint32_t stride:16; uint8_t reserved_1; uint8_t reserved_2;
               } lv_image_header_t;
typedef struct { lv_image_header_t header; uint32_t data_size; const uint8_t *data;
               } lv_image_dsc_t;
#define LV_IMAGE_HEADER_MAGIC 0x19u
#define LV_COLOR_FORMAT_RGB565 0x2Fu
#define LV_COLOR_FORMAT_RGB565A8 0x14u
#define LV_ALIGN_CENTER 1
#define LV_PART_MAIN 0
#define LV_OPA_COVER 255
typedef struct lv_obj_t lv_obj_t;
lv_obj_t *lv_image_create(lv_obj_t *parent);
void lv_image_set_src(lv_obj_t *obj, const void *src);
void lv_obj_move_background(lv_obj_t *obj);
void lv_obj_delete(lv_obj_t *obj);
lv_obj_t *lv_obj_align(lv_obj_t *obj, int base, lv_coord_t x, lv_coord_t y);
void lv_obj_set_style_image_opa(lv_obj_t *obj, int32_t v, int sel);
void lv_obj_set_style_transform_scale_x(lv_obj_t *obj, int32_t v, int sel);
void lv_obj_set_style_transform_scale_y(lv_obj_t *obj, int32_t v, int sel);
void lv_obj_set_style_transform_pivot_x(lv_obj_t *obj, int32_t v, int sel);
void lv_obj_set_style_transform_pivot_y(lv_obj_t *obj, int32_t v, int sel);
void lv_image_set_scale(lv_obj_t *obj, uint32_t zoom);
void lv_image_set_pivot(lv_obj_t *obj, int32_t x, int32_t y);
void lv_image_set_antialias(lv_obj_t *obj, _Bool aa);
""",
    "gallery/orb_photo_fmt.h": r"""
#pragma once
#include "esp_err.h"
#include "lvgl.h"
#define ORB_GAL_NAME_MAX 56
#define ORB_GAL_KEY_HEX 12
typedef struct { char name[ORB_GAL_NAME_MAX]; uint32_t size; char key[ORB_GAL_KEY_HEX + 1];
                 uint8_t status, reason, fails; } gal_row_t;
""",
    "gallery/orb_photo.h": r"""
#pragma once
#include "orb_photo_fmt.h"
#include <stdbool.h>
typedef gal_row_t orb_photo_row_t;
#define ORB_PHOTO_PLANE_FREE     0
#define ORB_PHOTO_PLANE_BUSY     1
#define ORB_PHOTO_PLANE_ABANDON  2
#define ORB_PHOTO_PLANE_OK       3
#define ORB_PHOTO_PLANE_FAIL     4
#define GAL_PLANE_NOCARD         1
#define GAL_PLANE_READ           2
#define GAL_PLANE_STALE          3
esp_err_t orb_photo_plane_request(int app_slot, const orb_photo_row_t *row, void *plane);
esp_err_t orb_photo_plane_request_quick(int app_slot, const orb_photo_row_t *row, void *plane);
uint8_t orb_photo_plane_poll(int app_slot, int *why);
void orb_photo_plane_abandon(int app_slot);
bool orb_photo_ready_row(int32_t i, orb_photo_row_t *out);
int orb_photo_ready_count(void);
bool orb_photo_page_live(void);          /* gal8-1, ruling 28 revised */
/* gal7-2 §2.3: the album seam the viewer maps to the app's states */
#define ORB_PHOTO_ALB_NO_ENGINE (-1000)
#define ORB_PHOTO_ALB_NO_ALBUM  (-1001)
#define ORB_PHOTO_ALB_SMALL     (-1002)
int32_t orb_photo_album_count(void);
int32_t orb_photo_album_name(int32_t i, char *buf, int32_t cap);
int32_t orb_photo_album_photos(int32_t i);
int32_t orb_photo_album_select(int32_t i);
/* §71.5: the owner API the scope step asks */
bool orb_photo_owner_is(const char *slug);
bool orb_photo_use(const char *slug);
uint32_t orb_photo_gen(void);
""",
    "gfx/orb_glass.h": r"""
#pragma once
#include <stddef.h>
void *orb_glass_alloc(size_t n);
void *orb_glass_alloc_only(size_t n);
void orb_glass_free(void *p);
""",
    "app/orb_app_wasm.h": r"""
#pragma once
#include <stddef.h>
#define ORB_APP_CAP 8
void orb_app_want_room(void);
""",
    "app/orb_ui.h": r"""
#pragma once
#include "lvgl.h"
lv_obj_t *orb_ui_screen(int slot);
""",
    "sd/orb_sd.h": r"""
#pragma once
#include <stdbool.h>
bool orb_sd_mounted(void);
bool orb_sd_usb_owned(void);
""",
}

MUTATIONS = []   # appended below, after HARNESS, so each old text is shown in context

HARNESS = r"""
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#include "gallery/orb_photos.h"
#include "gallery/orb_photo.h"

/* ---- the scripted glass -------------------------------------------------- */
static int glass[8];
bool orb_photos_on_glass(int slot) { return slot >= 0 && slot < 8 && glass[slot]; }

/* gal7: the host build of orb_photos.c exports its transition bookkeeping through this
 * witness (mirror of the module's host-only orb_photos_trans_t, field-for-field). */
typedef struct { int32_t kind, ms; unsigned long long start_us, until_us; } orb_photos_trans_t;
void orb_photos_trans_peek(int slot, orb_photos_trans_t *out);

/* ---- fakes: glass pool ----------------------------------------------------- */
#define PLANE_B 434312u                       /* 466*466*2, the pinned size */
static void *pool[16]; static int pool_n, pool_cap = 16, pool_fail;
static int allocs_, frees_, badfree_, want_, last_alloc_sz;
static int pool_idx(const void *p) { for (int i = 0; i < pool_n; i++) if (pool[i] == p) return i; return -1; }
void *orb_glass_alloc(size_t n) { allocs_++; last_alloc_sz = (int)n;
    if (pool_fail > 0) { pool_fail--; return NULL; }
    if (pool_n >= pool_cap) return NULL;
    void *p = malloc(n ? n : 1); pool[pool_n++] = p; return p; }
void *orb_glass_alloc_only(size_t n) { return orb_glass_alloc(n); }
/* per-object pose state (gal7): the A-op witnesses read the INCOMING and the OUTgoing
 * image separately, so align/opa/scale are recorded on the object, not globally. */
struct lv_obj_t { int kind, idx, del, opa, scl, pvx, pvy, alx, aly, slot; };   /* kind 1 = screen, 2 = image */
static int job;                                   /* the seam's job, declared early for the witnesses */
static void *req_dst;
static int uaf_, dangle_;
static struct lv_obj_t *cur_img;
static const lv_image_dsc_t *src_dsc;
void orb_glass_free(void *p) { int i = pool_idx(p);
    if (i < 0) { if (p) badfree_++; return; }         /* NULL is legal, like the real one */
    if (p == req_dst && (job == 1 || job == 3)) uaf_++;   /* the worker may still be writing it */
    if (cur_img && !cur_img->del && src_dsc && src_dsc->data == p) dangle_++;  /* shown, then freed */
    pool[i] = pool[--pool_n]; frees_++; free(p); }
void orb_app_want_room(void) { want_++; }

/* ---- fakes: the card and the SD ------------------------------------------- */
/* sd_m is the card in the socket, sd_u USB disk mode holding it. The two are not independent
 * the way the firmware is not: a card handed to USB is unmounted, so `mounted` answers false
 * while the computer owns the volume (main/usb/orb_usb_msc.c unmounts before the claim). */
static int sd_m = 1, sd_u = 0;
bool orb_sd_mounted(void) { return sd_m && !sd_u; }
bool orb_sd_usb_owned(void) { return sd_u; }

/* ---- fakes: the gal2-2 seam (rows + plane jobs) ---------------------------- */
#define ROWS_N 8
static orb_photo_row_t rows[ROWS_N]; static int rows_rdy[ROWS_N], rc_val;
static int rr_calls, rc_calls;
bool orb_photo_ready_row(int32_t i, orb_photo_row_t *out) { rr_calls++;
    if (i < 0 || i >= ROWS_N || !rows_rdy[i]) return false;
    *out = rows[i]; return true; }
int orb_photo_ready_count(void) { rc_calls++; return rc_val; }

static int reqs_, abds_, polls_, req_err, req_slot;        /* job: 1 pending, 2 done, 3 abandoned */
static int req_kind;                        /* 0 = the last ask was a sharp read, 1 = a quick one */
static char q[64];                                          /* scripted poll answers */
static int fail_why;
esp_err_t orb_photo_plane_request(int s, const orb_photo_row_t *row, void *plane) { reqs_++;
    if (req_err) { req_err = 0; return ESP_ERR_INVALID_ARG; }
    if (s < 0 || s >= 8 || !row || !plane) return ESP_ERR_INVALID_ARG;
    req_slot = s; req_dst = plane; job = 1; req_kind = 0; return ESP_OK; }
esp_err_t orb_photo_plane_request_quick(int s, const orb_photo_row_t *row, void *plane)
{                                            /* gal6 §3: the same seam, the peek's file behind it */
    const esp_err_t e = orb_photo_plane_request(s, row, plane);
    if (e == ESP_OK) req_kind = 1;
    return e; }
/* The settle's scripted clock (gal6 §3): the suite owns uptime_us through this seam, exactly
 * as it owns the glass through orb_photos_on_glass, so a 300 ms wait is one op, not a sleep. */
static unsigned long long fx_us = 1000000;
uint64_t orb_photos_uptime_us(void) { return (uint64_t)fx_us; }
uint8_t orb_photo_plane_poll(int s, int *why) { (void)s; polls_++; *why = 0;
    if (q[0]) { char c = *q; memmove(q, q + 1, strlen(q));
        switch (c) {
        case 'b': return ORB_PHOTO_PLANE_BUSY;
        case 'o': job = 2; return ORB_PHOTO_PLANE_OK;
        case 'f': job = 2; *why = fail_why; return ORB_PHOTO_PLANE_FAIL;
        case 'a': job = 3; return ORB_PHOTO_PLANE_ABANDON;
        case 'r': job = 0; return ORB_PHOTO_PLANE_FREE;
        } }
    if (job == 3) job = 0;                                  /* FREE after an abandon: the worker is done */
    return job == 1 ? ORB_PHOTO_PLANE_BUSY : ORB_PHOTO_PLANE_FREE; }
void orb_photo_plane_abandon(int s) { (void)s; abds_++; if (job == 1) job = 3; }
static int fx_page_busy;                             /* gal8-1: a page's card lease is live */
bool orb_photo_page_live(void) { return fx_page_busy != 0; }
/* ---- fakes: the gal7-2 album seam (ruling 25: the four the viewer maps) ------------
 * The scripted answers arrive as rc numbers; album_name's fake keeps the engine's
 * own rule that a cap too small is refused whole, so the viewer's mapping is the
 * only thing under test at this height. The call counters let a gate check say the
 * engine was never reached, not merely that the answer looked right. */
static int ab_cnt = 2, ab_nm = -1001, ab_ph = 7, ab_sel = 0;
static char ab_nm_txt[64] = "Beach";
static int ab_cnt_c, ab_nm_c, ab_ph_c, ab_sel_c, ab_nm_i, ab_nm_cap;
int32_t orb_photo_album_count(void) { ab_cnt_c++; return ab_cnt; }
int32_t orb_photo_album_name(int32_t i, char *buf, int32_t cap) {
    ab_nm_c++; ab_nm_i = i; ab_nm_cap = cap;
    if (ab_nm < 0) return ab_nm;
    if (cap < (int32_t)(strlen(ab_nm_txt) + 1)) return ORB_PHOTO_ALB_SMALL;
    snprintf(buf, (size_t)cap, "%s", ab_nm_txt);
    return (int32_t)strlen(ab_nm_txt); }
int32_t orb_photo_album_photos(int32_t i) { ab_ph_c++; (void)i; return ab_ph; }
int32_t orb_photo_album_select(int32_t i) { ab_sel_c++; (void)i; return ab_sel; }
/* ---- fakes: §71's owner and the slot-slug seam ------------------------------------
 * Every slot is app "aa" and "aa" owns the engine unless a check says otherwise, so the
 * suite's older checks run exactly as they did before the scope step existed. use() records
 * what it was asked and answers the scripted verdict, taking the engine when it is true. */
static char fx_owner[32] = "aa", fx_slug[8][32], use_last[32] = "-";
static int fx_use_ok = 1, use_c, gen_c;
bool orb_photo_owner_is(const char *slug) { return slug && fx_owner[0] && strcmp(fx_owner, slug) == 0; }
bool orb_photo_use(const char *slug) { use_c++; snprintf(use_last, sizeof use_last, "%s", slug);
    if (fx_use_ok) snprintf(fx_owner, sizeof fx_owner, "%s", slug);
    return fx_use_ok != 0; }
uint32_t orb_photo_gen(void) { gen_c++; return 42u; }
const char *orb_photos_slot_slug(int slot) {
    if (slot < 0 || slot >= 8 || strcmp(fx_slug[slot], "-") == 0) return NULL;
    return fx_slug[slot]; }
/* ---- fakes: LVGL and the page screens --------------------------------------
 * gal7: every pose property is recorded PER OBJECT (the transition's witnesses must say
 * what img and img2 are each doing), and nmax records the worst case the design's memory
 * rule allows: 8 slots x 2 images, never a third. */
static struct lv_obj_t screens[8], objs[64]; static int nobjs, nmax;
static int creates_, dels_, mbg_, aligns_, parent_slot = -1, dbl_del;
static int src_pool = -1; static int adx, ady;
static int cur_opa, cur_scl;                    /* last pose set, any object */
lv_obj_t *orb_ui_screen(int slot) { return (lv_obj_t *)&screens[slot]; }
lv_obj_t *lv_image_create(lv_obj_t *parent) { struct lv_obj_t *p = (struct lv_obj_t *)parent;
    parent_slot = p->idx; creates_++;
    struct lv_obj_t *o = &objs[nobjs++]; o->kind = 2; o->idx = nobjs - 1; o->del = 0;
    o->opa = 255; o->scl = 256; o->pvx = 0; o->pvy = 0; o->alx = 0; o->aly = 0; o->slot = p->idx;
    return (lv_obj_t *)o; }
void lv_obj_move_background(lv_obj_t *o) { (void)o; mbg_++; }
void lv_obj_delete(lv_obj_t *o) { struct lv_obj_t *x = (struct lv_obj_t *)o;
    if (x->del) { dbl_del = 1; }
    x->del = 1; dels_++; }
void lv_image_set_src(lv_obj_t *o, const void *src) { cur_img = (struct lv_obj_t *)o; src_dsc = (const lv_image_dsc_t *)src;
    src_pool = pool_idx(src_dsc->data); }
lv_obj_t *lv_obj_align(lv_obj_t *o, int base, lv_coord_t x, lv_coord_t y) {
    struct lv_obj_t *v = (struct lv_obj_t *)o;
    (void)base; aligns_++; adx = x; ady = y; v->alx = x; v->aly = y; return o; }
void lv_obj_set_style_image_opa(lv_obj_t *o, int32_t v, int sel) {
    (void)sel; struct lv_obj_t *x = (struct lv_obj_t *)o; x->opa = v; cur_opa = v; }
void lv_obj_set_style_transform_scale_x(lv_obj_t *o, int32_t v, int sel) {
    (void)sel; struct lv_obj_t *x = (struct lv_obj_t *)o; x->scl = v; cur_scl = v; }
void lv_obj_set_style_transform_scale_y(lv_obj_t *o, int32_t v, int sel) {
    (void)sel; ((struct lv_obj_t *)o)->scl = v; }
void lv_obj_set_style_transform_pivot_x(lv_obj_t *o, int32_t v, int sel) {
    (void)sel; ((struct lv_obj_t *)o)->pvx = v; }
void lv_obj_set_style_transform_pivot_y(lv_obj_t *o, int32_t v, int sel) {
    (void)sel; ((struct lv_obj_t *)o)->pvy = v; }
void lv_image_set_scale(lv_obj_t *o, uint32_t v) {
    struct lv_obj_t *x = (struct lv_obj_t *)o; x->scl = (int)v; cur_scl = (int)v; }
void lv_image_set_pivot(lv_obj_t *o, int32_t x, int32_t y) {
    ((struct lv_obj_t *)o)->pvx = x; ((struct lv_obj_t *)o)->pvy = y; }
void lv_image_set_antialias(lv_obj_t *o, _Bool aa) { (void)o; (void)aa; }
/* gal8: the alpha plane behind the source the last set_src named, when it carries one */
#define ALPHA_AT(x, y) ((src_dsc && src_dsc->header.cf == LV_COLOR_FORMAT_RGB565A8) \
    ? (int)src_dsc->data[434312u + (y) * 466u + (x)] : -1)
/* gal8: the rim-only fill against every pixel computed the plain way, the same float steps */
static int alpha_mismatch(void) {
    if (!src_dsc || src_dsc->header.cf != LV_COLOR_FORMAT_RGB565A8) return -1;
    const unsigned char *a = src_dsc->data + 434312u;
    const float c = 466 / 2.0f; int bad = 0;
    for (int y = 0; y < 466; y++) for (int x = 0; x < 466; x++) {
        const float dx = x + 0.5f - c, dy = y + 0.5f - c;
        float v = c - sqrtf(dx * dx + dy * dy) + 0.5f;
        if (v < 0.0f) v = 0.0f;
        if (v > 1.0f) v = 1.0f;
        if (a[y * 466 + x] != (unsigned char)(v * 255.0f + 0.5f)) bad++;
    }
    return bad; }
static int live_objs(void) { int n = 0;
    for (int i = 0; i < nobjs; i++) if (objs[i].kind == 2 && !objs[i].del) n++;
    if (n > nmax) nmax = n;                    /* the run's peak: 8 slots x 2, never more */
    return n; }

/* ---- the captured warning --------------------------------------------------- */
static char lbuf[256];
void photos_logw(const char *tag, const char *fmt, ...) { (void)tag; va_list ap; va_start(ap, fmt);
    vsnprintf(lbuf, sizeof lbuf, fmt, ap); va_end(ap); }

/* the transition dump's view of one object: opa, scale, align-x (-1/-99999 = none live) */
static void oview(const struct lv_obj_t *v, int *opa, int *scl, int *ax) {
    if (!v) { *opa = -1; *scl = -1; *ax = -99999; return; }
    *opa = v->opa; *scl = v->scl; *ax = v->alx; }
static int slot_imgs(int slot, const struct lv_obj_t **v, int max) {
    int n = 0;
    for (int i = 0; i < nobjs && n < max; i++)
        if (objs[i].kind == 2 && !objs[i].del && objs[i].slot == slot) v[n++] = &objs[i];
    return n; }
static int dslot;                                  /* the D dump's window (gal7): slot read */

/* ---- ops ---------------------------------------------------------------------
 * S slot on | M m u | W i name key | V i | K n | Q codes | E (request errors once)
 * C cap | Z n | H n (fail why) | X slot i (show) | B slot b (note_glass)
 * A slot i kind ms (swap, gal7) | J slot (the D dump's window)
 * L slot (release) | U slot (unbind) | N slot dx dy (nudge) | P slot (ready)
 * T slot (count) | Y slot (app_bytes) | O slot (service) | D (state dump)
 * G slot i (glance) | F us (set the settle's clock) | R (orb_photos_debug's own string)
 * §71: w slot slug ("-" = an empty slot) | o owner ("-" = none) | x use-verdict | g slot (gen)
 *      e (the owner dump: owner, use calls, its last slug, gen calls, engine reads)  */
int main(int argc, char **argv)
{
    (void)argc;
    for (int i = 0; i < 8; i++) { screens[i].kind = 1; screens[i].idx = i; snprintf(fx_slug[i], 32, "aa"); }
    for (int i = 1; i < argc; i++) {
        const char *o = argv[i];
        int a = 0, b = 0, c = 0;
        if (o[0] == 'S') { a = atoi(argv[++i]); b = atoi(argv[++i]); glass[a] = b; }
        else if (o[0] == 'M') { a = atoi(argv[++i]); b = atoi(argv[++i]); sd_m = a; sd_u = b; }
        else if (o[0] == 'W') {
            a = atoi(argv[++i]);
            snprintf(rows[a].name, sizeof rows[a].name, "%s", argv[++i]);
            snprintf(rows[a].key, sizeof rows[a].key, "%s", argv[++i]);
            rows[a].size = 1000; rows_rdy[a] = 1; }
        else if (o[0] == 'V') { a = atoi(argv[++i]); rows_rdy[a] = 0; }
        else if (o[0] == 'K') { a = atoi(argv[++i]); rc_val = a; }
        else if (o[0] == 'Q') { strncat(q, argv[++i], sizeof q - strlen(q) - 1); }
        else if (o[0] == 'a') { fx_page_busy = atoi(argv[++i]); }   /* gal8-1: a page in use */
        else if (o[0] == 'E') { req_err = 1; }
        else if (o[0] == 'C') { a = atoi(argv[++i]); pool_cap = a; }
        else if (o[0] == 'Z') { a = atoi(argv[++i]); pool_fail = a; }
        else if (o[0] == 'H') { a = atoi(argv[++i]); fail_why = a; }
        else if (o[0] == 'X') { a = atoi(argv[++i]); b = atoi(argv[++i]);
            printf("SHOW %d\n", (int)orb_photos_show(a, b)); }
        else if (o[0] == 'G') { a = atoi(argv[++i]); b = atoi(argv[++i]);
            printf("GLANCE %d\n", (int)orb_photos_glance(a, b)); }
        else if (o[0] == 'A') { a = atoi(argv[++i]); b = atoi(argv[++i]); c = atoi(argv[++i]);
            printf("SWAP %d\n", (int)orb_photos_swap(a, b, c, atoi(argv[++i]))); }
        else if (o[0] == 'J') { dslot = atoi(argv[++i]); }
        else if (o[0] == 'F') { fx_us = strtoull(argv[++i], NULL, 10); printf("US %llu\n", fx_us); }
        else if (o[0] == 'R') { char db[256]; orb_photos_debug(db, sizeof db);
            printf("DBG [%s]\n", db); }
        else if (o[0] == 'B') { a = atoi(argv[++i]); b = atoi(argv[++i]);
            orb_photos_note_glass(a, b != 0); printf("NOTE\n"); }
        else if (o[0] == 'L') { a = atoi(argv[++i]); orb_photos_release(a); printf("REL\n"); }
        else if (o[0] == 'U') { a = atoi(argv[++i]); orb_photos_unbind(a); printf("UNBD\n"); }
        else if (o[0] == 'N') { a = atoi(argv[++i]); b = atoi(argv[++i]); c = atoi(argv[++i]);
            printf("NUDGE %d\n", (int)orb_photos_nudge(a, b, c)); }
        else if (o[0] == 'k') { ab_cnt = atoi(argv[++i]); }        /* gal7-2: script the engine */
        else if (o[0] == 'z') { ab_nm = atoi(argv[++i]);
            snprintf(ab_nm_txt, sizeof ab_nm_txt, "%s", argv[++i]); }
        else if (o[0] == 'l') { ab_ph = atoi(argv[++i]); }
        else if (o[0] == 'y') { ab_sel = atoi(argv[++i]); }
        else if (o[0] == 'I') { a = atoi(argv[++i]);
            printf("ACNT %d\n", (int)orb_photos_album_count(a)); }
        else if (o[0] == 'n') { a = atoi(argv[++i]); b = atoi(argv[++i]); c = atoi(argv[++i]);
            char nb[64]; memset(nb, 0xAA, sizeof nb);
            const int32_t r = orb_photos_album_name(a, b, nb, c);
            printf("ANM %d %d %s\n", (int)r, (int)((unsigned char)nb[0] == 0xAAu),
                   r >= 0 ? nb : "-"); }
        else if (o[0] == 't') { a = atoi(argv[++i]); b = atoi(argv[++i]);
            printf("APHS %d\n", (int)orb_photos_album_photos(a, b)); }
        else if (o[0] == 'u') { a = atoi(argv[++i]); b = atoi(argv[++i]);
            printf("ASEL %d\n", (int)orb_photos_album_select(a, b)); }
        else if (o[0] == 'v') {
            printf("ABW %d %d %d %d %d %d\n", ab_cnt_c, ab_nm_c, ab_ph_c, ab_sel_c,
                   ab_nm_i, ab_nm_cap); }
        else if (o[0] == 'w') { a = atoi(argv[++i]); snprintf(fx_slug[a], 32, "%s", argv[++i]); }
        else if (o[0] == 'o') { const char *v = argv[++i];
            snprintf(fx_owner, sizeof fx_owner, "%s", strcmp(v, "-") ? v : ""); }
        else if (o[0] == 'x') { fx_use_ok = atoi(argv[++i]); }
        else if (o[0] == 'g') { a = atoi(argv[++i]); printf("GEN %d\n", (int)orb_photos_gen(a)); }
        else if (o[0] == 'e') {
            printf("OWN %s use %d last %s gen %d rr %d rc %d ab %d %d %d %d reqs %d\n",
                   fx_owner[0] ? fx_owner : "-", use_c, use_last, gen_c, rr_calls, rc_calls,
                   ab_cnt_c, ab_nm_c, ab_ph_c, ab_sel_c, reqs_); }
        else if (o[0] == 'P') { a = atoi(argv[++i]); printf("READY %d\n", orb_photos_ready(a)); }
        else if (o[0] == 'T') { a = atoi(argv[++i]); printf("COUNT %d\n", orb_photos_count(a)); }
        else if (o[0] == 'Y') { a = atoi(argv[++i]); printf("BYTES %d\n", (int)orb_photos_app_bytes(a)); }
        else if (o[0] == 'O') { a = atoi(argv[++i]); orb_photos_service(a); printf("SVC\n"); }
        else if (o[0] == 'D') {
            const struct lv_obj_t *sv[4]; int ns = slot_imgs(dslot, sv, 4);
            int o1a, o1s, o1x, o2a, o2s, o2x;
            oview(ns > 0 ? sv[0] : NULL, &o1a, &o1s, &o1x);
            if (ns > 1) oview(sv[1], &o2a, &o2s, &o2x);
            else if (ns == 1) { o2a = o1a; o2s = o1s; o2x = o1x; }   /* the viewer stands alone */
            else { o2a = -1; o2s = -1; o2x = -99999; }
            orb_photos_trans_t tr; orb_photos_trans_peek(dslot, &tr);
            int pv2 = (ns > 1) ? sv[1]->pvx : -1;   /* ZOOM pivot witness (== pvy by construction) */
            int lov = live_objs();                  /* updates nmax BEFORE the dump reads it */
            long long tleft = 0; int tms = (int)tr.ms;
            if (tr.until_us) {                        /* live: left is the pump's own arithmetic */
                tleft = fx_us < tr.until_us ? (long long)((tr.until_us - fx_us + 999) / 1000) : 0;
                if (tms > (int)((tr.until_us - tr.start_us) / 1000)) tms = (int)((tr.until_us - tr.start_us) / 1000);
            }
            printf("STATE held %d allocs %d frees %d badfree %d dbl_del %d want %d reqs %d abds %d polls %d"
                   " kind %d us %llu"
                   " rr %d rc %d create %d dels %d mbg %d aligns %d pslot %d srcd %u srcp %d dstp %d"
                   " uaf %d dangle %d adx %d ady %d asz %d mag %u cf %u w %u h %u stride %u dsize %u"
                   " dslot %d objs %d opa1 %d opa2 %d scl2 %d pv2 %d x1 %d x2 %d trans %d,%d,%lld,%d objs_peak %d"
                   " acen %d acor %d arim %d amis %d"
                   " log [%s]\n",
                   pool_n, allocs_, frees_, badfree_, dbl_del, want_, reqs_, abds_, polls_,
                   req_kind, fx_us,
                   rr_calls, rc_calls, creates_, dels_, mbg_, aligns_, parent_slot,
                   src_dsc ? (unsigned)((size_t)src_dsc & 0xffffu) : 0u, src_pool,
                   pool_idx(req_dst), uaf_, dangle_, adx, ady, last_alloc_sz,
                   src_dsc ? (unsigned)src_dsc->header.magic : 0u,
                   src_dsc ? (unsigned)src_dsc->header.cf : 0u,
                   src_dsc ? (unsigned)src_dsc->header.w : 0u,
                   src_dsc ? (unsigned)src_dsc->header.h : 0u,
                   src_dsc ? (unsigned)src_dsc->header.stride : 0u,
                   src_dsc ? (unsigned)src_dsc->data_size : 0u,
                   dslot, lov, o1a, o2a, o2s, pv2, o1x, o2x,
                   (int)tr.kind, tms, tleft, ns, nmax,
                   ALPHA_AT(233, 233), ALPHA_AT(0, 0), ALPHA_AT(0, 215), alpha_mismatch(), lbuf);   /* (0,215): 34 % on the rim */
            q[0] = 0; lbuf[0] = 0;   /* consumed: later dumps read clean */
        }
    }
    return 0;
}
"""


def build(src, hdr, d):
    # the module compiles VERBATIM: real orb_photos.{c,h} under fake headers, in a
    # tmpdir tree that keeps their ../ includes honest (same layout as main/gallery/).
    for sub in ("gallery", "gfx", "app", "sd"):
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    for name, text in FAKES.items():
        open(os.path.join(d, name), "w").write(text)
    open(os.path.join(d, "gallery", "orb_photos.c"), "w").write(src)
    open(os.path.join(d, "gallery", "orb_photos.h"), "w").write(hdr)
    open(os.path.join(d, "h.c"), "w").write(HARNESS)
    exe = os.path.join(d, "h")
    r = subprocess.run(["gcc", "-std=c11", "-O1", "-Wall", "-Wextra", "-Werror",
                        "-I", d, "-o", exe,
                        os.path.join(d, "gallery", "orb_photos.c"),
                        os.path.join(d, "h.c"), "-lm"],
                       capture_output=True, text=True)
    if r.returncode:
        raise SystemExit("compile failed:\n" + r.stderr)
    return exe


def run(exe, *ops, env=None):
    args = []
    for a in ops:
        args += str(a).split()
    e = dict(os.environ)
    if env:
        e.update(env)
    return [ln.split() for ln in subprocess.run(
        [exe] + args, capture_output=True, text=True, env=e).stdout.splitlines()]


def trans(ln):
    """The D dump's transition quad: kind, ms, ms_left, live images on the dump's slot."""
    f = field(ln, "trans")
    return [int(x) for x in f.split(",")] if f else [0, 0, 0, 0]


def field(ln, name):
    return ln[ln.index(name) + 1]


def num(ln, k):
    return int(field(ln, k)) if k in ln else 0


def deltas(a, b):
    """counter deltas between two STATE dumps"""
    return {k: num(b, k) - num(a, k) for k in
            ("allocs", "frees", "want", "reqs", "abds", "polls", "rr", "rc",
             "create", "dels", "mbg", "aligns")}


# the prologue almost every scenario starts from: glass up on slot 0, card
# mounted, two ready rows, room for a pair
def prologue(extra=()):
    return ("S 0 1", "M 1 0", "W 0 a.jpg 0123456789ab", "W 1 b.jpg fedcba987654",
            "K 2") + tuple(extra)


def checks(exe, quiet=False):
    fails = 0

    def ck(c, what):
        nonlocal fails
        if not quiet:
            print(("ok    " if c else "FAIL  ") + what)
        fails += not c

    def lines(*ops, **kw):
        return run(exe, *ops, **kw)
    # ---- gates, in order, and each one posts nothing ----------------------
    l = lines("P 0")[0]
    ck(l == ["READY", "-7"], "a cold slot is off the glass: ready() says HIDDEN")
    ck(lines("X -1 0") == [["SHOW", "-1"]] and lines("X 8 0") == [["SHOW", "-1"]]
       and lines("P -1") == [["READY", "-1"]] and lines("P 8") == [["READY", "-1"]]
       and lines("Y -1") == [["BYTES", "0"]],
       "slots the table cannot name are refused everywhere (DENIED, zero bytes)")
    # HIDDEN precedes everything: no card AND a bad row, and still -7, no request
    ls = lines("M 0 0", "X 0 3", "D")
    ck(ls[0] == ["SHOW", "-7"], "off glass is the FIRST gate, before the card gate")
    ck(num(ls[1], "reqs") == 0 and num(ls[1], "allocs") == 0, "a HIDDEN refusal costs nothing at all")
    # NOCARD precedes RANGE
    ls = lines("S 0 1", "M 0 0", "X 0 3", "D")
    ck(ls[0] == ["SHOW", "-2"], "on glass with no card mounted is NOCARD, even for a bad row")
    ck(num(ls[1], "reqs") == 0, "NOCARD posts nothing")
    ls = lines("S 0 1", "M 1 1", "X 0 3")
    ck(ls[0] == ["SHOW", "-2"], "MSC holding the card is NOCARD too")
    # RANGE: mounted, in range of nothing — row 5 not scripted
    ls = lines("S 0 1", "M 1 0", "K 0", "X 0 5", "D")
    ck(ls[0] == ["SHOW", "-3"] and num(ls[1], "reqs") == 0, "an unready row is RANGE and posts nothing")

    # ---- two-or-zero allocation, retryable --------------------------------
    # pool room for exactly one plane: the attempt allocates the first, fails
    # the second, frees the first, nudges the reclaimer, and answers NOROOM
    ls = lines("C 1", "W 0 a.jpg 0123456789ab", "K 1", "S 0 1", "X 0 0", "D")
    st = ls[1]
    ck(ls[0] == ["SHOW", "-4"], "a pair that cannot fully fit answers NOROOM")
    ck(num(st, "held") == 0, "two-or-zero: the half pair did not survive the refusal")
    ck(num(st, "allocs") == 2 and num(st, "frees") == 1, "both halves were asked for, the taken half was returned")
    ck(num(st, "want") == 1, "NOROOM asks the OS for room (reclaim may free the pool)")
    ck(num(st, "reqs") == 0, "NOROOM posts no job")
    ck(num(st, "asz") == 651468, "each plane is asked for as 466*466*3 = 651,468 bytes: colour, then alpha")
    # ready() carries the NOROOM verdict until a show clears it
    ck(field(lines("C 1", "W 0 a.jpg 0123456789ab", "K 1", "S 0 1", "X 0 0", "P 0")[-1], "READY") == "-4",
       "after a refused show, ready() says NOROOM")
    # memory is dynamic: room appears, the retry works, and the verdict dies
    ls = lines("C 1", "W 0 a.jpg 0123456789ab", "K 1", "S 0 1", "X 0 0", "C 16", "X 0 0", "P 0", "Y 0")
    ck(ls[1] == ["SHOW", "0"], "the next show() allocates again — NOROOM is not a permanent stamp")
    ck(ls[2] == ["READY", "-6"], "with a pull in flight, ready() says LOADING")
    ck(ls[3] == ["BYTES", str(PAIR)], "the held pair is 868,624 bytes, visible through app_bytes")
    # forced first-alloc failure (Z) behaves the same
    ls = lines("Z 1", "S 0 1", "W 0 a.jpg 0123456789ab", "K 1", "X 0 0", "D")
    ck(ls[0] == ["SHOW", "-4"] and num(ls[1], "held") == 0,
       "a first-half refusal answers NOROOM with nothing held")
    # ---- the swap, and only on OK -------------------------------------------
    # fresh show posts one request against the back plane of a fresh pair
    ls = lines(*prologue(), "X 0 0", "D")
    st = ls[1]
    ck(ls[0] == ["SHOW", "0"], "show(0,0) on a ready row with room is OK")
    ck(num(st, "reqs") == 1 and num(st, "held") == 2, "one job posted against the held pair")
    ck(num(st, "rr") == 1, "the row was read through ready_row exactly once")
    # BUSY and an adopted ABANDON mark change nothing
    ls = lines(*prologue(), "X 0 0", "Q b", "O 0", "D", "Q a", "O 0", "D")
    ck(field(ls[2], "srcp") == "-1" and field(ls[2], "held") == "2" and field(ls[4], "held") == "2",
       "BUSY and ABANDON polls leave the pair and the (empty) front plane untouched")
    # ruling 28, revised (gal8-1, owner 2026-11-20): a page in use never holds the slideshow.
    # The viewer posts its read with the page's card lease live; the worker waits for the page
    # between its own pieces instead, which costs a photo its seconds and not its turn.
    ls = lines(*prologue(), "X 0 0", "Q o", "O 0", "a 1", "X 0 1", "D", "X 0 1", "D")
    ck(ls[2] == ["SHOW", "0"] and num(ls[3], "reqs") == 2,
       "a page in use: show(1) over photo 0 answers OK and posts its read all the same")
    ck(num(ls[5], "reqs") == 3, "and the next ask posts again: the door never closes on a page")
    ls = lines(*prologue(), "a 1", "X 0 0", "D")
    ck(ls[0] == ["SHOW", "0"] and num(ls[1], "reqs") == 1,
       "with nothing up yet, a page in use does not hold back the first photo either")
    ls = lines(*prologue(), "a 1", "G 0 0", "D")
    ck(ls[0] == ["GLANCE", "0"] and num(ls[1], "reqs") == 1,
       "a quick look goes out with the page's lease live too: a glance is a read like any other")
    # a read still running is still running: a BUSY pass keeps the pull, ready() says LOADING,
    # and the OK that follows swaps it in (Gold, 2026-11-19: a BUSY pass cleared the pull, the app
    # re-asked every second, each ask re-armed the entry, and no read ever landed)
    ls = lines(*prologue(), "X 0 0", "Q b", "O 0", "P 0", "Q b", "O 0", "P 0", "Q o", "O 0", "P 0", "D")
    ck(ls[2] == ["READY", "-6"] and ls[4] == ["READY", "-6"],
       "BUSY passes keep the pull in flight: ready() stays LOADING, not NONE")
    ck(ls[6] == ["READY", "0"] and num(ls[7], "reqs") == 1,
       "the OK after them swaps photo 0 in, and only the one request was ever posted")
    # OK swaps: image created on slot 0's screen, backgrounded, src is the
    # requested plane, described by a static TRUE_COLOR RGB565 dsc
    ls = lines(*prologue(), "X 0 0", "D", "Q o", "O 0", "D", "P 0")
    st1, st2 = ls[1], ls[3]
    d = deltas(st1, st2)
    ck(d["create"] == 1 and d["mbg"] == 1 and num(st2, "pslot") == 0,
       "the first swap creates the viewer image on the slot's own screen and moves it to the background")
    ck(num(st2, "srcp") >= 0 and field(st2, "srcp") == field(st1, "dstp"),
       "the image shows exactly the plane the request was posted against (the back plane)")
    ck(num(st2, "mag") == 0x19 and num(st2, "cf") == 0x2F and num(st2, "w") == 466
       and num(st2, "h") == 466 and num(st2, "stride") == 932 and num(st2, "dsize") == 434312,
       "the descriptor is TRUE_COLOR RGB565 466x466 stride 932, 434,312 bytes")
    ck(ls[4] == ["READY", "0"], "after the swap, ready() answers the shown card index")
    # the roles exchanged: the next show posts against the OTHER plane, and
    # the second swap hands the image the other descriptor (service-static)
    ls = lines(*prologue(), "X 0 0", "D", "Q o", "O 0", "D", "X 0 1", "Q o", "O 0", "D")
    ck(deltas(ls[3], ls[6])["reqs"] == 1
       and field(ls[1], "dstp") != "-1" and field(ls[6], "dstp") != "-1"
       and field(ls[1], "dstp") != field(ls[6], "dstp"),
       "after a swap the next pull is posted against the other half of the pair")
    ck(int(field(ls[3], "srcd")) != int(field(ls[6], "srcd")) and int(field(ls[6], "srcd")) != 0,
       "the second swap hands the image the OTHER static descriptor (alternating, service-owned)")
    # repeat show of the shown card: OK, nothing re-pointed, no job
    ls = lines(*prologue(), "X 0 0", "Q o", "O 0", "D", "X 0 0", "D")
    ck(ls[3] == ["SHOW", "0"] and deltas(ls[2], ls[4])["reqs"] == 0 and deltas(ls[2], ls[4])["allocs"] == 0,
       "re-showing the card already on glass answers OK and posts nothing")
    # the same index naming ANOTHER card (an album switch, a rebuilt index) is a new photo: the
    # index alone is no identity (Gold, 2026-11-20: switching to an album whose photo 0 met the
    # old album's photo 0 kept the old photo up for a whole interval)
    ls = lines(*prologue(), "X 0 0", "Q o", "O 0", "D", "W 0 c.jpg 00aa00aa00aa", "X 0 0", "D",
               "Q o", "O 0", "X 0 0", "D")
    ck(ls[3] == ["SHOW", "0"] and deltas(ls[2], ls[4])["reqs"] == 1,
       "show(i) when i now names a different card (same index, new key) posts a read")
    ck(ls[6] == ["SHOW", "0"] and deltas(ls[4], ls[7])["reqs"] == 0,
       "once that card has landed, re-showing it is ruling 14's nothing again")
    ls = lines(*prologue(), "X 0 0", "Q o", "O 0", "D", "W 0 c.jpg 00aa00aa00aa", "G 0 0", "D")
    ck(ls[3] == ["GLANCE", "0"] and deltas(ls[2], ls[4])["reqs"] == 1,
       "a glance at index i that now names a different card posts the quick read")
    # newest wins while in flight
    ls = lines(*prologue(), "X 0 0", "X 0 1", "D", "Q o", "O 0", "P 0")
    ck(num(ls[2], "reqs") == 2 and num(ls[2], "held") == 2,
       "a show while a pull is in flight re-arms (newest wins) against the same pair")
    ck(ls[4] == ["READY", "1"], "the newest card is the one that lands")
    # ---- FAIL keeps the shown card and the pair; the log names the card -----
    ls = lines(*prologue(), "X 0 0", "Q o", "O 0", "D", "X 0 1", "H 2", "Q f", "O 0", "D", "P 0", "Y 0", "O 0", "D")
    st_fail = ls[5]
    ck("a.jpg" not in " ".join(ls[5][ls[5].index("log"):]) and "b.jpg" in " ".join(ls[5])
       and "fedcba987654" in " ".join(ls[5]) and "why=2" in " ".join(ls[5]),
       "the FAIL log names the card that died with its key and the seam's why")
    ck(num(st_fail, "held") == 2 and ls[6] == ["READY", "0"] and ls[7] == ["BYTES", str(PAIR)],
       "a FAIL keeps the shown card, the pair, and the bytes charged")
    ck(deltas(st_fail, ls[9])["polls"] == 0, "after a FAIL the marker clears: service polls nothing further")
    # a queue-refused post (ESP_OK, entry straight back to FREE) clears the marker
    ls = lines(*prologue(), "X 0 0", "Q r", "O 0", "P 0", "D", "X 0 0", "D")
    ck(ls[2] == ["READY", "-5"], "a refused post leaves the instance idle (NONE), pair standing")
    ck(deltas(ls[3], ls[5])["reqs"] == 1, "and the very next show() is the retry")
    # a request that answers an error denies the show but keeps the fresh pair
    ls = lines(*prologue(), "E", "X 0 0", "P 0", "D")
    ck(ls[0] == ["SHOW", "-1"] and num(ls[2], "held") == 2 and ls[1] == ["READY", "-5"],
       "a seam-level refusal answers DENIED with the pair standing for a retry")

    # ---- glass loss: abandon, no linger, free at the first FREE --------------
    # shown + in flight, then the glass goes: image dies, job abandoned, the
    # pair STAYS (the worker may still be writing) until poll says FREE
    ls = lines(*prologue(), "X 0 0", "Q o", "O 0", "D", "X 0 1", "D", "S 0 0", "B 0 0", "D",
               "Q ar", "O 0", "D", "O 0", "D", "P 0")
    st_shown = ls[4]
    ck(ls[5] == ["NOTE"] and deltas(st_shown, ls[6])["dels"] == 1
       and deltas(st_shown, ls[6])["abds"] == 1,
       "detach deletes the image and abandons the in-flight job")
    ck(num(ls[6], "held") == 2 and num(ls[6], "badfree") == 0,
       "an orphaned pair is NOT freed at detach — the worker may still be writing it")
    ck(num(ls[8], "held") == 2, "an ABANDON poll does not reap it either")
    ck(num(ls[10], "held") == 0 and deltas(ls[8], ls[10])["frees"] == 2,
       "the first poll answering FREE reaps the orphaned pair — the service's one free")
    ck(ls[11] == ["READY", "-7"], "off glass, ready() says HIDDEN even with a stale shown index")
    # the shown card is gone with the reaped pair: the slot reads NONE, show() works fresh
    ls = lines(*prologue(), "X 0 0", "Q o", "O 0", "S 0 0", "B 0 0", "Q ar", "O 0", "O 0", "S 0 1", "B 0 1", "P 0", "X 0 0", "D")
    ck(ls[6] == ["READY", "-5"] and num(ls[8], "reqs") == 2,
       "after an orphan reap the slot reads NONE and a fresh show re-posts")
    # a glass loss with NOTHING in flight frees at once — there is no linger minute
    ls = lines(*prologue(), "X 0 0", "Q o", "O 0", "D", "S 0 0", "B 0 0", "D", "S 0 1", "B 0 1", "P 0")
    ck(num(ls[2], "held") == 2 and num(ls[4], "held") == 0,
       "detach with an idle pair frees it immediately: no linger anywhere")
    ck(ls[5] == ["NOTE"], "re-attach after that loss is quiet (the shown card died with the pair)")
    # attach restores nothing on its own: the slot reads NONE until a fresh show
    ck(lines(*prologue(), "B 0 1", "P 0") == [["NOTE"], ["READY", "-5"]],
       "attach on a virgin slot leaves it NONE")
    ck(lines("S 0 1", "W 0 a.jpg 0123456789ab", "K 1", "X 0 0", "Q o", "O 0", "M 1 1", "B 0 1", "P 0") ==
       [["SHOW", "0"], ["SVC"], ["NOTE"], ["READY", "-2"]],
       "with MSC holding the card, attach leaves ready() at NOCARD (the frozen pair stands)")
    # ---- release and unbind: zero held, both forget everything ----------------
    ls = lines(*prologue(), "X 0 0", "Q o", "O 0", "D", "N 0 1 1", "L 0", "D", "P 0", "T 0")
    ck(num(ls[2], "held") == 2 and num(ls[5], "held") == 0 and deltas(ls[2], ls[5])["frees"] == 2
       and deltas(ls[2], ls[5])["dels"] == 1,
       "release frees the pair (zero glass bytes through the public door) and deletes the image")
    ck(ls[6] == ["READY", "-5"], "release forgets the shown card: a slot with a card reads NONE")
    ck(num(ls[5], "badfree") == 0, "and the frees were all pool-clean")
    ls = lines(*prologue(), "X 0 0", "Q o", "O 0", "D", "U 0", "D")
    ck(num(ls[4], "held") == 0 and deltas(ls[2], ls[4])["dels"] == 0 and deltas(ls[2], ls[4])["frees"] == 2,
       "unbind frees exactly like release but never deletes the image — the page tree dies with it")
    ls = lines(*prologue(), "X 0 0", "Q o", "O 0", "U 0", "X 0 1", "Q o", "O 0", "D")
    ck(num(ls[5], "create") == 2, "after unbind the next viewer is created fresh (the forgotten object is gone)")
    ck(lines(*prologue(), "L 0") == [["REL"]], "release on a virgin slot is a clean no-op")
    # every door, including the awkward ones (design §5 "Freeing": the same orphaned
    # path): with a read running, release and unbind ORPHAN the pair — the worker may be
    # mid-piece, or in the expand after the last piece, writing the back plane — and the
    # first poll that says the job ended frees it. The fake's uaf counts a plane freed
    # while its job is pending or abandoned-unanswered: the bug this rule exists for.
    ls = lines(*prologue(), "X 0 0", "S 0 0", "B 0 0", "S 0 1", "L 0", "D", "O 0", "D")
    ck(num(ls[3], "held") == 2 and num(ls[3], "uaf") == 0,
       "release from the orphaned-in-flight door keeps the pair until the worker is done")
    ck(num(ls[5], "held") == 0 and num(ls[5], "uaf") == 0 and num(ls[5], "badfree") == 0,
       "and the next service pass, the job ended, frees it (zero held, never under the worker)")
    ls = lines(*prologue(), "X 0 0", "L 0", "D", "Q a", "O 0", "D", "O 0", "D")
    ck(num(ls[2], "held") == 2 and num(ls[2], "uaf") == 0 and deltas(ls[0], ls[2])["abds"] == 1,
       "release with a read running abandons it and orphans the pair (revoke, cap gate, uninstall)")
    ck(num(ls[4], "held") == 2 and num(ls[6], "held") == 0 and num(ls[6], "uaf") == 0,
       "an ABANDON poll keeps the released orphan, the FREE after it reaps it")
    ls = lines(*prologue(), "X 0 0", "U 0", "D", "O 0", "D")
    ck(num(ls[2], "held") == 2 and num(ls[2], "uaf") == 0 and deltas(ls[0], ls[2])["dels"] == 0,
       "unbind with a read running orphans the pair and never touches the dying page")
    ck(num(ls[4], "held") == 0 and num(ls[4], "uaf") == 0, "and the job's end frees it")
    # a released slot is never serviced under its own number again (uninstall): ANY
    # slot's service pass reaps it once the job ends, and not before
    ls = lines(*prologue(), "X 0 0", "L 0", "Q b", "O 1", "D", "O 1", "D")
    ck(num(ls[3], "held") == 2 and num(ls[5], "held") == 0 and num(ls[5], "uaf") == 0,
       "another slot's service reaps a released slot's orphan once its job ends, not while BUSY")
    # released mid-pull, the slot reads NONE, never LOADING for a read nobody will see
    ck(lines(*prologue(), "X 0 0", "L 0", "P 0") == [["SHOW", "0"], ["REL"], ["READY", "-5"]],
       "a released slot with its orphan still draining reads NONE")
    # an orphan is never re-used or shown: back on the glass before the worker drained,
    # show() answers NOROOM and posts nothing; once the job ends, the next show() reaps
    # the orphan, takes a fresh pair, and what it shows is never freed under the image
    ls = lines(*prologue(), "X 0 0", "Q o", "O 0", "X 0 1", "S 0 0", "B 0 0", "S 0 1", "B 0 1",
               "D", "Q a", "X 0 0", "P 0", "D", "X 0 0", "D", "Q o", "O 0", "O 0", "D")
    st0, st1, st2, st3 = ls[5], ls[8], ls[10], ls[13]
    ck(ls[6] == ["SHOW", "-4"] and deltas(st0, st1)["reqs"] == 0 and deltas(st0, st1)["allocs"] == 0,
       "show() over a draining orphan answers NOROOM: no request, no second pair")
    ck(ls[7] == ["READY", "-4"], "and ready() carries that NOROOM until the retry")
    ck(ls[9] == ["SHOW", "0"] and deltas(st1, st2)["frees"] == 2 and deltas(st1, st2)["allocs"] == 2
       and deltas(st1, st2)["reqs"] == 1,
       "the retry reaps the ended orphan, allocates a fresh pair and posts once")
    ck(num(st3, "uaf") == 0 and num(st3, "dangle") == 0 and num(st3, "held") == 2 and num(st3, "srcp") >= 0,
       "the new card swaps in and stays shown: nothing freed under the worker or the image")
    ck(lines("L -1") == [["REL"]] and lines("U -1", "P 0") == [["UNBD"], ["READY", "-7"]],
       "bad slots: release denies, unbind ignores")

    # ---- the service never touches the card seam while idle -------------------
    ls = lines(*prologue(), "X 0 0", "Q o", "O 0", "D", "O 0", "O 0", "O 0", "D")
    d = deltas(ls[2], ls[6])
    ck(d["polls"] == 0 and d["rr"] == 0 and d["rc"] == 0 and d["reqs"] == 0 and d["abds"] == 0,
       "three idle service ticks: zero polls, zero ready_row/ready_count, zero requests")
    ck(num(ls[6], "held") == num(ls[2], "held") == 2, "and the held pair stands while idle")

    # ---- count and ready without a worker -------------------------------------
    ck(lines("M 1 0", "K 7", "T 0") == [["COUNT", "7"]], "count reads the served READY count as a state, no scan")
    ck(lines("M 0 0", "T 0", "M 1 1", "T 0") == [["COUNT", "-2"], ["COUNT", "-2"]],
       "count says NOCARD with no card mounted or MSC holding it")
    ck(lines("T -1") == [["COUNT", "-1"]], "count denies a slot the table cannot name")
    ls = lines("M 1 0", "K 7", "T 0", "D")
    ck(num(ls[1], "rr") == 0 and num(ls[1], "reqs") == 0, "count touches no row and posts no job")

    # ---- the nudge: clamp, off-glass storage, swap survival, release reset ----
    ls = lines(*prologue(), "X 0 0", "Q o", "O 0", "D", "N 0 9 -9", "D", "N 0 -4 7", "D")
    ck(ls[3] == ["NUDGE", "0"] and field(ls[4], "adx") == "2" and field(ls[4], "ady") == "-2",
       "nudge clamps each axis to [-2,2] and moves the image at once (OK)")
    ck(ls[5] == ["NUDGE", "0"] and field(ls[6], "adx") == "-2" and field(ls[6], "ady") == "2",
       "the clamp bites on both ends and the newest word replaces the old")
    ls = lines(*prologue(), "X 0 0", "Q o", "O 0", "D", "S 0 0", "B 0 0", "N 0 -9 9",
               "S 0 1", "X 0 1", "Q o", "O 0", "D")
    ck(ls[4] == ["NUDGE", "-7"], "nudge off glass answers HIDDEN")
    ck(num(ls[2], "aligns") == 1, "the first swap aligned the fresh image once")
    ck(deltas(ls[2], ls[7])["aligns"] == 1 and field(ls[7], "adx") == "-2" and field(ls[7], "ady") == "2",
       "the clamped offset was stored anyway: the next created image lands at it")
    ls = lines(*prologue(), "S 0 0", "N 0 1 0", "D", "S 0 1", "X 0 0", "Q o", "O 0", "D")
    ck(num(ls[1], "aligns") == 0, "off glass, nudge draws nothing itself")
    ck(field(ls[4], "adx") == "1" and field(ls[4], "ady") == "0",
       "the swap lands the stored offset on the fresh image (the nudge survives swaps)")
    ls = lines(*prologue(), "X 0 0", "Q o", "O 0", "N 0 2 2", "L 0", "X 0 0", "Q o", "O 0", "D")
    ck(field(ls[6], "adx") == "0" and field(ls[6], "ady") == "0",
       "release resets the nudge: the next viewer sits centered")

    # ---- USB mid-view: the frozen card and its bytes stand, gates answer -------
    ls = lines(*prologue(), "X 0 0", "Q o", "O 0", "D", "M 1 1", "P 0", "X 0 0", "Y 0", "D")
    ck(ls[3] == ["READY", "-2"] and ls[4] == ["SHOW", "-2"] and ls[5] == ["BYTES", str(PAIR)]
       and num(ls[6], "held") == 2 and deltas(ls[2], ls[6])["dels"] == 0,
       "MSC mid-view: gates say NOCARD but the frozen card, image and 868,624 B all stand")
    ls = lines(*prologue(), "X 0 0", "Q o", "O 0", "M 1 1", "M 1 0", "P 0")
    ck(ls[2] == ["READY", "0"], "and MSC letting go returns the shown index")

    # ---- FAIL landed while the pair was orphaned ------------------------------
    # detach mid-pull orphans the pair with the job in flight; a FAIL is the worker's
    # last word just as FREE is (after its writes), so that pass reaps the orphan
    ls = lines(*prologue(), "X 0 0", "S 0 0", "B 0 0", "Q f", "O 0", "D", "O 0", "D")
    ck(num(ls[3], "held") == 0 and num(ls[3], "uaf") == 0 and deltas(ls[3], ls[5])["frees"] == 0,
       "a FAIL that lands while orphaned reaps the pair in that pass, never presenting it")

    # ---- the per-slot service touches nobody else -----------------------------
    ls = lines("S 0 1", "S 1 1", "M 1 0", "W 0 a.jpg 0123456789ab", "K 1",
               "X 1 0", "D", "O 0", "D", "Q o", "O 1", "D", "P 1")
    ck(num(ls[1], "polls") == 0, "service(0) does not poll slot 1's entry")
    ck(num(ls[3], "polls") == 0 and num(ls[3], "held") == 2,
       "service(0) leaves slot 1's job and pair standing (untouched, unpolled)")
    ck(ls[6] == ["READY", "0"], "and service(1) is the pass that lands slot 1's card")

    # ---- glance: the gates, the quick post, the debt (gal6 §3) ----------------
    # the gates in show()'s order; each refusal posts nothing
    ls = lines("G 0 0", "D")
    ck(ls[0] == ["GLANCE", "-7"], "off glass a glance is HIDDEN, the first gate, same as show")
    ck(num(ls[1], "reqs") == 0 and num(ls[1], "allocs") == 0, "and it costs nothing at all")
    ls = lines("S 0 1", "M 0 0", "G 0 3", "D")
    ck(ls[0] == ["GLANCE", "-2"], "NOCARD outranks RANGE for a glance too")
    ck(num(ls[1], "reqs") == 0, "a NOCARD glance posts nothing")
    ls = lines("S 0 1", "M 1 1", "G 0 0")
    ck(ls[0] == ["GLANCE", "-2"], "MSC holding the card is NOCARD for glances too")
    ls = lines(*prologue(), "G 0 5", "D")
    ck(ls[0] == ["GLANCE", "-3"] and num(ls[1], "reqs") == 0, "an unready row is RANGE, posted nothing")
    ls = lines("C 1", "S 0 1", "W 0 a.jpg 0123456789ab", "K 1", "G 0 0", "D")
    ck(ls[0] == ["GLANCE", "-4"], "a pair that cannot fit answers NOROOM, glance included")
    ck(num(ls[1], "allocs") == 2 and num(ls[1], "frees") == 1 and num(ls[1], "reqs") == 0,
       "two-or-zero holds for the glance's pair: the half pair was returned, no job posted")
    # the seam refusing the quick post is DENIED, with the pair kept for the retry
    ls = lines(*prologue(), "E", "G 0 0", "D", "R")
    ck(ls[0] == ["GLANCE", "-1"], "a refused quick post is DENIED, like show's")
    ck(num(ls[1], "allocs") == 2 and num(ls[1], "reqs") == 1,
       "the pair stands ready, the request never landed (the fake counts the refused ask)")
    ck("s" not in ls[2][1] and "g" not in ls[2][1],
       "and the debug line owes no settle for a glance that never started: %s" % ls[2][1])
    # the happy path: quick posted, pair standing, LOADING verdict, g and s on the debug line
    ls = lines(*prologue(), "G 0 0", "D", "P 0", "R")
    ck(ls[0] == ["GLANCE", "0"], "glance at a ready row with room is OK")
    ck(num(ls[1], "reqs") == 1 and num(ls[1], "allocs") == 2 and num(ls[1], "kind") == 1,
       "exactly one job, the same two-plane pair, and the seam was asked the QUICK variant")
    ck(ls[2] == ["READY", "-6"], "ready() says LOADING while the peek is in flight, exactly like a show")
    ck("0:0:-1:0:0:0gs0" in ls[3][1],
       "the debug line marks the pull a glance and names the settle's row: %s" % ls[3][1])
    # the settle counts from the quick look LANDING, never from the click (Gold, 2026-11-19: a
    # settle counted from the glance fired while the quick read still queued behind a sharp
    # one, and its sharp ask turned the quick read away — the owner saw the old wait)
    ls = lines(*prologue(), "G 0 0", "F 2000000", "O 0", "D", "R")
    ck(num(ls[3], "reqs") == 1 and "gs0" in ls[4][1],
       "a settle never fires while its quick look is still in flight, however long it runs: %s"
       % ls[4][1])
    # landed: soft, owed; not a microsecond early; then one SHARP ask onto the same pair
    ls = lines(*prologue(), "G 0 0", "Q o", "O 0", "P 0", "R", "F 1299999", "O 0", "D",
               "F 1300000", "O 0", "D", "R")
    ck(ls[2] == ["READY", "0"], "the quick look lands and ready() answers its card")
    ck("0:-1:0:0:0:1fs0" in ls[3][1], "it is up soft, with its sharp read owed: %s" % ls[3][1])
    ck(num(ls[6], "reqs") == 1, "no sharp ask inside 300 ms of the landing")
    ck(num(ls[9], "reqs") == 2 and num(ls[9], "kind") == 0 and num(ls[9], "allocs") == 2,
       "at 300 ms after the landing: one SHARP ask, onto the same pair")
    ck(ls[10][1] == "[0:0:0:0:0:1f]",
       "the soft look stays up while the sharp read runs, and nothing more is owed: %s" % ls[10][1])
    # the sharp read lands: the photo is in focus and the slot is a plain shown card
    ls = lines(*prologue(), "G 0 0", "Q o", "O 0", "F 1300000", "O 0", "Q o", "O 0", "P 0", "R")
    ck(ls[5] == ["READY", "0"] and ls[6][1] == "[0:-1:0:0:0:1]",
       "the sharp swap lands the glance's card in focus: no f, no g, no s: %s" % ls[6][1])
    # a glance at the soft card while its settle runs is answered; it does not restart anything
    ls = lines(*prologue(), "G 0 0", "Q o", "O 0", "G 0 0", "D", "R")
    ck(ls[2] == ["GLANCE", "0"] and num(ls[3], "reqs") == 1 and "fs0" in ls[4][1],
       "glancing again at the soft card posts nothing and keeps its debt: %s" % ls[4][1])
    # a show of the soft card is a request for focus: the sharp read goes now
    ls = lines(*prologue(), "G 0 0", "Q o", "O 0", "X 0 0", "D", "R")
    ck(ls[2] == ["SHOW", "0"] and num(ls[3], "reqs") == 2 and num(ls[3], "kind") == 0,
       "show(i) with i's quick look up posts the sharp read at once (not ruling 14's nothing)")
    ck("s" not in ls[4][1].split(":")[-1], "and the settle's debt is gone: %s" % ls[4][1])
    # a re-glance while the quick read is in flight is an accepted no-op, not a restart
    ls = lines(*prologue(), "G 0 0", "F 1299000", "G 0 0", "D", "R")
    ck(ls[2] == ["GLANCE", "0"] and num(ls[3], "reqs") == 1,
       "glancing again at the card already peeking posts no second job")
    ck("gs0" in ls[4][1] and num(ls[3], "allocs") == 2,
       "the original debt stands on the original pair: %s" % ls[4][1])
    # a show of another card kills the pending settle: the user's move supersedes it
    ls = lines(*prologue(), "G 0 0", "Q o", "O 0", "X 0 1", "F 1300000", "O 0", "D", "R")
    ck(num(ls[5], "reqs") == 2 and num(ls[5], "kind") == 0,
       "show(1) over a soft glance of 0 is one sharp ask, and the deadline adds none")
    ck("s" not in ls[6][1].split(":")[-1], "no settle debt survives a show: %s" % ls[6][1])
    # a glance at the card already sharp-up is ruling 14's nothing: OK, no job, no debt
    ls = lines(*prologue(), "X 0 0", "Q o", "O 0", "D", "G 0 0", "D", "R")
    ck(ls[3] == ["GLANCE", "0"] and deltas(ls[2], ls[4])["reqs"] == 0
       and deltas(ls[2], ls[4])["allocs"] == 0,
       "a glance at the shown card answers OK and posts nothing")
    ck("s" not in ls[5][1].split(":")[-1], "and no settle is owed for what is already up: %s" % ls[5][1])
    # a glance that replaces a running SHARP pull re-arms with the quick job; its landing
    # starts the settle, which ends on the plate
    ls = lines(*prologue(), "X 0 1", "G 0 0", "D", "Q o", "O 0", "F 1300000", "O 0", "D", "R")
    ck(num(ls[2], "reqs") == 2 and num(ls[2], "kind") == 1,
       "glancing while a show is in flight re-arms the pull with the quick read")
    ck(num(ls[6], "reqs") == 3 and num(ls[6], "kind") == 0,
       "and 300 ms after the quick look lands, the sharp read of the glance's card")
    # the settle's quiet refusals, after the landing: reasons a sharp read is now pointless
    for cmd, what in (("S 0 0", "glass gone"), ("M 0 0", "card out"), ("V 0", "row gone READY")):
        ls = lines(*prologue(), "G 0 0", "Q o", "O 0", cmd, "F 1300000", "O 0", "D", "R")
        ck(num(ls[4], "reqs") == 1 and "s" not in ls[5][1].split(":")[-1],
           "%s between the landing and the deadline: the debt dies quiet: %s" % (what, ls[5][1]))
    # a released slot's orphan takes its settle's reason with it
    ls = lines(*prologue(), "G 0 0", "L 0", "R", "F 1300000", "O 0", "D")
    ck(ls[2][1] == "[0:0:-1:0:1:0]",
       "release orphans the peeking pair and buries its settle with it: %s" % ls[2][1])
    ck(num(ls[5], "reqs") == 1 and num(ls[5], "frees") == 2 and num(ls[5], "held") == 0,
       "and the due settle posts nothing: the orphan reaps in that pass, the debt is gone")

    # ---- gal7 §1: the swap — the app names it, the OS draws the promotion ------------
    # Silent ops (scripting) print nothing, so the rows below pick their witnesses by
    # line tag rather than by count: ST/N = the STATE dumps in order, SWAP/GLANCE/SHOW/
    # READY/DBG the answers they name. AIMG adds the rows the glance and settle rows script.
    AIMG = prologue(extra=("W 2 c.jpg c23456789ab", "W 3 d.jpg d23456789ab",
                           "W 4 e.jpg e23456789ab", "W 5 f.jpg f23456789ab"))

    def st_of(ls, k):
        return [l for l in ls if l and l[0] == "STATE"][k]

    def one(ls, tag):
        g = [l for l in ls if l and l[0] == tag]
        assert len(g) == 1, (tag, ls)
        return g[0]

    # row 1: the ask posts, the promotion poses — two live images, the incoming at t=0
    ls = lines(*prologue(extra=("W 2 c.jpg c23456789ab",)), "X 0 0", "Q o", "O 0", "D",
               "A 0 1 1 400", "D", "Q o", "O 0", "D")
    stB, stC = st_of(ls, 1), st_of(ls, 2)
    ck(one(ls, "SWAP") == ["SWAP", "0"], "swap at a ready row with a shown card is OK — the ask, not the animation")
    ck(trans(stC) == [1, 400, 400, 2],
       "the pull lands into a live transition, not a cut: trans %s with two images" % trans(stC))
    ck(num(stC, "opa2") == 0 and num(stC, "x1") == 0 and num(stC, "x2") == 0,
       "posed at t=0: the incoming image is fully transparent (BLEND), the outgoing unmoved")
    ck(num(stC, "allocs") == 2 and deltas(stB, stC)["create"] == 1 and deltas(stB, stC)["dels"] == 0,
       "one LVGL object created, zero planes: the pair stays two-or-zero through a transition")

    # row 2: mid-pose on the scripted clock — opa follows §3's arithmetic exactly
    ls = lines(*prologue(extra=("W 2 c.jpg c23456789ab",)), "X 0 0", "Q o", "O 0",
               "A 0 1 1 400", "Q o", "O 0", "F 1100000", "O 0", "D")
    ck(trans(st_of(ls, 0)) == [1, 400, 300, 2] and num(st_of(ls, 0), "opa2") == 64,
       "at t=0.25 of a 400 ms BLEND: opa2 64 (255t rounded), trans 1,400,300,2 — the pump poses, not sleeps")
    ck(num(st_of(ls, 0), "x1") == 0 and num(st_of(ls, 0), "x2") == 0,
       "BLEND never moves the planes: both images hold the nudge")

    # row 2b: SLIDE_L poses off the right edge and drags both planes at half-time
    ls = lines(*prologue(extra=("W 2 c.jpg c23456789ab",)), "X 0 0", "Q o", "O 0",
               "A 0 1 2 400", "Q o", "O 0", "D", "F 1200000", "O 0", "D")
    sts = [l for l in ls if l and l[0] == "STATE"]
    ck(trans(sts[0]) == [2, 400, 400, 2] and num(sts[0], "x2") == 466 and num(sts[0], "x1") == 0,
       "SLIDE_L at t=0: the incoming image waits one width off the right edge (x2 466), the old unmoved")
    ck(trans(sts[1]) == [2, 400, 200, 2] and num(sts[1], "x2") == 233 and num(sts[1], "x1") == -233,
       "at half-time the pair has crossed halves of their travel together: x2 233, x1 -233 (the mirror)")

    # row 2c: ZOOM pushes the new photo in from 125 %, fading it in (gal8: the image's own scale,
    # never under 100 % — a plane's black corners must stay outside the round glass)
    ls = lines(*prologue(extra=("W 2 c.jpg c23456789ab",)), "X 0 0", "Q o", "O 0",
               "A 0 1 4 400", "Q o", "O 0", "D", "F 1200000", "O 0", "D")
    sts = [l for l in ls if l and l[0] == "STATE"]
    ck(trans(sts[0]) == [4, 400, 400, 2] and num(sts[0], "scl2") == 141 and num(sts[0], "pv2") == 233,
       "ZOOM at t=0: the new photo at 55 % (141) about the centre (233), the old one round it")
    ck(trans(sts[1]) == [4, 400, 200, 2] and num(sts[1], "scl2") == 242,
       "at half-time it has eased most of the way (1-(1-t)^3 = 0.875): scl2 242")
    ck(num(sts[0], "cf") == 0x14 and num(sts[0], "dsize") == 651468 and num(sts[0], "stride") == 932,
       "the growing photo is drawn WITH its alpha (RGB565A8, 651,468 bytes, colour stride 932)")
    ck(num(sts[0], "acen") == 255 and num(sts[0], "acor") == 0 and 0 < num(sts[0], "arim") < 255,
       "its alpha: opaque at the centre, clear in the corner, antialiased at the rim — no black square")
    ck(num(sts[0], "amis") == 0,
       "the rim-only fill equals every pixel of the plain per-pixel formula (%d differ)" % num(sts[0], "amis"))

    # row 3: the deadline finishes — forward, once, into the single-image state
    ls = lines(*prologue(extra=("W 2 c.jpg c23456789ab",)), "X 0 0", "Q o", "O 0", "D",
               "A 0 1 1 400", "D", "Q o", "O 0", "F 1400000", "O 0", "D", "P 0", "Y 0")
    stA, stB, stC = st_of(ls, 0), st_of(ls, 1), st_of(ls, 2)
    ck(trans(stC) == [0, 0, 0, 1] and deltas(stB, stC)["dels"] == 1,
       "at the deadline the promotion completes: img2 deleted once, exactly one image live, trans cleared")
    ck(field(stC, "srcp") == field(stB, "dstp") and int(field(stC, "srcp")) >= 0,
       "finished forward: img names the new front plane, the one the swap posted against")
    ck(num(stC, "x1") == 0 and num(stC, "opa1") == 255,
       "the nudge re-asserts at finish: x1 0, opa1 255 (the outgoing never moved for BLEND)")
    ck(num(stC, "dbl_del") == 0 and num(stC, "uaf") == 0 and num(stC, "dangle") == 0,
       "no double delete, no use-after-free, no dangling source")
    ck(num(stC, "held") == 2 and one(ls, "READY") == ["READY", "1"]
       and one(ls, "BYTES") == ["BYTES", str(PAIR)],
       "the pair still stands charged, and ready() names the promoted card")

    # row 4: a door before the pull lands cancels the recorded transition — newest ask wins
    ls = lines(*prologue(extra=("W 2 c.jpg c23456789ab",)), "X 0 0", "Q o", "O 0",
               "A 0 1 1 400", "Q b", "O 0", "X 0 2", "D", "Q o", "O 0", "D")
    sts = [l for l in ls if l and l[0] == "STATE"]
    ck([l for l in ls if l and l[0] == "SHOW"][-1] == ["SHOW", "0"],
       "show over an unlanded swap ask is the normal re-arm: OK")
    ck(trans(sts[0]) == [0, 0, 0, 1],
       "the door cleared the standing intent: trans %s — one image, nothing animating" % trans(sts[0]))
    ck(num(sts[0], "frees") == 0 and num(sts[0], "allocs") == 2,
       "and the held pair stands untouched: frees 0 for a pair still held")
    ck(trans(sts[1]) == [0, 0, 0, 1], "the re-armed pull lands as the plain cut the show asked for")

    # row 4b: a door DURING a live promotion finishes it forward, synchronously
    ls = lines(*prologue(extra=("W 2 c.jpg c23456789ab",)), "X 0 0", "Q o", "O 0", "D",
               "A 0 1 1 400", "Q o", "O 0", "X 0 2", "D", "P 0")
    stL, stR = st_of(ls, 0), st_of(ls, 1)
    ck(trans(stR) == [0, 0, 0, 1] and num(stR, "dbl_del") == 0 and num(stR, "uaf") == 0
       and deltas(stL, stR)["dels"] == 1,
       "show mid-promotion finishes it synchronously: img2 gone, one image, no dangling object")
    ck(one(ls, "READY") == ["READY", "1"],
       "and finishes it FORWARD: ready() still names the promoted photo, never a rollback")

    # row 5: the glass goes away mid-promotion (note_glass door), then the release door
    ls = lines(*prologue(extra=("W 2 c.jpg c23456789ab",)), "X 0 0", "Q o", "O 0", "D",
               "A 0 1 1 400", "Q o", "O 0", "S 0 0", "B 0 0", "D", "O 0", "D")
    stL, stR = st_of(ls, 0), st_of(ls, 1)
    ck(deltas(stL, stR)["dels"] == 2 and num(stR, "objs") == 0,
       "detach deletes BOTH image objects (dels up two) and leaves none live")
    ck(trans(stR) == [0, 0, 0, 0] and num(stR, "uaf") == 0 and num(stR, "dangle") == 0
       and num(stR, "dbl_del") == 0,
       "the promotion bookkeeping is dead clean off glass — the witness that nothing was deleted twice")
    ck(num(stR, "held") == 0 and num(stR, "frees") == 2,
       "nothing in flight at the detach: the pair goes now, exactly as today")
    ls = lines(*prologue(extra=("W 2 c.jpg c23456789ab",)), "X 0 0", "Q o", "O 0", "D",
               "A 0 1 1 400", "Q o", "O 0", "L 0", "D", "P 0")
    stL, stR = st_of(ls, 0), st_of(ls, 1)
    ck(deltas(stL, stR)["dels"] == 2 and num(stR, "objs") == 0 and trans(stR)[0] == 0,
       "release mid-promotion deletes both images and the marker: none live, trans cleared")
    ck(num(stR, "uaf") == 0 and num(stR, "dangle") == 0 and num(stR, "dbl_del") == 0,
       "the release door frees nothing under the worker and deletes nothing twice")
    ck(one(ls, "READY") == ["READY", "-5"], "the released slot reads NONE")

    # row 6: the read itself fails — forward as a cut, intent and all
    ls = lines(*prologue(extra=("W 2 c.jpg c23456789ab",)), "X 0 0", "Q o", "O 0", "D",
               "A 0 1 1 400", "H 2", "Q f", "O 0", "D", "P 0")
    stL, stR = st_of(ls, 0), st_of(ls, 1)
    ck(trans(stR) == [0, 0, 0, 1],
       "a FAIL clears the standing intent too: trans %s, one image, no promotion waiting on a dead read"
       % trans(stR))
    ck(one(ls, "READY") == ["READY", "0"] and num(stR, "held") == 2,
       "the shown card and pair survive the failure exactly as a failed show's would")
    ck(deltas(stL, stR)["dels"] == 0, "nothing was created for the failed pull, so nothing was deleted")

    # row 7: a glance is NEVER animated, and a swap's 300 ms runs during its promotion
    ls = lines(*AIMG, "G 0 4", "Q o", "O 0", "D", "R", "A 0 5 1 400", "Q o", "O 0",
               "F 1300000", "O 0", "D", "F 1400000", "O 0", "D")
    sts = [l for l in ls if l and l[0] == "STATE"]
    ck(num(sts[0], "objs") == 1 and trans(sts[0]) == [0, 0, 0, 1] and num(sts[0], "mbg") == 1,
       "the peek's own promotion is a cut: one image, no second ever created for a glance")
    ck("fs4" in one(ls, "DBG")[1], "and the glance's settles ride on as always: %s" % one(ls, "DBG")[1])
    ck(one(ls, "SWAP") == ["SWAP", "0"],
       "the swap that followed is OK — the newest ask won: the peek's settle died at this door, "
       "as gal6 §3 already rules for a show over a settling glance")
    ck(num(sts[1], "reqs") == 2 and trans(sts[1]) == [1, 400, 100, 2] and num(sts[1], "opa2") == 191,
       "at the settle's dead 300 ms nothing re-arms, and the promotion is mid-pose (opa2 191): "
       "the swap's own 400 ms runs on, the settle's window passing DURING it, not before or after")
    ck(trans(sts[2]) == [0, 0, 0, 1], "and it lands, as everything does, with one image")

    # row 7b: a glance over a LIVE promotion — the door finishes it forward FIRST, and the
    # soft look can never inherit a dissolving promotion (ruling 24's last sentence, bitten
    # at the door the guard stands behind)
    ls = lines(*AIMG, "X 0 0", "Q o", "O 0", "D", "A 0 1 1 400", "Q o", "O 0",
               "G 0 2", "D", "Q o", "O 0", "F 1300000", "O 0", "D", "Q o", "O 0", "D")
    sts = [l for l in ls if l and l[0] == "STATE"]
    ck(trans(sts[1]) == [0, 0, 0, 1] and num(sts[1], "objs") == 1
       and deltas(sts[0], sts[1])["dels"] == 1 and num(sts[1], "dbl_del") == 0 and num(sts[1], "uaf") == 0,
       "a glance at a live promotion finishes it at its door: img2 gone synchronously, one image, "
       "then the quick read posts — a soft look never dissolves (the doorless mutant leaves two)")
    ck(num(sts[2], "reqs") == 4 and num(sts[2], "kind") == 0,
       "and the glance keeps its own settle: at its 300 ms the SHARP read posts, kind 0, "
       "nothing transition about it")
    ck(trans(sts[3]) == [0, 0, 0, 1] and num(sts[3], "objs") == 1,
       "the sharp read lands clean: no stale intent survived the whole peek/sharp dance")

    # row 8: kind outside the offer is RANGE at the hand, and nothing moves
    ls = lines(*prologue(extra=("W 2 c.jpg c23456789ab",)), "X 0 0", "Q o", "O 0", "D",
               "A 0 1 9 400", "D")
    stL, stR = st_of(ls, 0), st_of(ls, 1)
    ck(one(ls, "SWAP") == ["SWAP", "-3"], "kind 9 answers RANGE \u2014 the same answer an index out of range gives")
    ck(deltas(stL, stR)["reqs"] == 0 and deltas(stL, stR)["create"] == 0,
       "and a refused kind posts nothing and creates nothing: the gates were never reached")
    ck(trans(stR) == [0, 0, 0, 1], "no marker moved, no intent recorded: trans %s" % trans(stR))
    ck(lines("A 0 1 -1 400") == [["SWAP", "-3"]], "kind -1 answers RANGE too, and is judged before the glass")

    # a swap at the photo already up, in focus: ruling 14's nothing, and no animation either
    ls = lines(*prologue(extra=("W 2 c.jpg c23456789ab",)), "X 0 0", "Q o", "O 0", "D",
               "A 0 0 1 400", "D", "P 0", "G 0 0", "D")
    stL, stR = st_of(ls, 0), st_of(ls, 1)
    ck(one(ls, "SWAP") == ["SWAP", "0"] and deltas(stL, stR)["reqs"] == 0 and num(stR, "mbg") == 1,
       "a swap to the shown sharp photo answers OK, posts nothing, and creates no image")
    ck(one(ls, "READY") == ["READY", "0"], "and ready() keeps answering its index across the nothing")
    ck(one(ls, "GLANCE") == ["GLANCE", "0"] and num(st_of(ls, 2), "reqs") == 1,
       "the un-kept intent dies at the next door instead of ambushing a later pull")

    # row 9: the clamp \u2014 1500 is the ceiling, 80 the floor, 0 the cut, NONE always the cut
    ls = lines(*prologue(extra=("W 2 c.jpg c23456789ab",)), "X 0 0", "Q o", "O 0",
               "A 0 1 1 99999", "D", "A 0 1 1 5", "D", "A 0 1 1 0", "D", "A 0 1 0 400", "D",
               "Q o", "O 0", "D")
    sts = [l for l in ls if l and l[0] == "STATE"]
    ck(trans(sts[0])[:2] == [1, 1500], "99999 ms clamps to 1500")
    ck(trans(sts[1])[:2] == [1, 80], "5 ms clamps to 80")
    ck(trans(sts[2])[:2] == [1, 0], "ms 0 records a cut whatever kind says")
    ck(trans(sts[3])[:2] == [0, 0], "kind NONE clears the intent outright")
    ck(trans(sts[4]) == [0, 0, 0, 1],
       "and it lands as a plain cut \u2014 the newest ask (NONE) is the one the pull carries")

    # row 10: the new call is the old call: gates, in order, unchanged
    ck(lines("A 0 1 1 400") == [["SWAP", "-7"]], "off glass a swap is HIDDEN, the first gate, as show's")
    ck(lines("S 0 1", "M 0 0", "A 0 1 1 400") == [["SWAP", "-2"]], "no card is NOCARD for a swap too")
    ck(lines("S 0 1", "M 1 1", "A 0 9 1 400") == [["SWAP", "-2"]],
       "NOCARD outranks RANGE for a swap, bad row and all (the order is show's)")
    ls = lines(*prologue(extra=("W 2 c.jpg c23456789ab",)), "X 0 1", "A 0 5 1 400", "D", "Q o", "O 0", "D")
    sts = [l for l in ls if l and l[0] == "STATE"]
    ck(one(ls, "SWAP") == ["SWAP", "-3"] and num(sts[0], "reqs") == 1,
       "an unready row is RANGE and posts nothing, kind or no kind")
    ck(trans(sts[0]) == [0, 0, 0, 0] and trans(sts[1]) == [0, 0, 0, 1] and num(sts[1], "mbg") == 1,
       "and a refused ask records NO intent: the pull already in flight lands as the plain cut it "
       "was posted as (a front that records on refusals would animate this promotion: trans 1,400,400,2)")
    ck(lines("C 1", "S 0 1", "W 0 a.jpg 0123456789ab", "K 1", "A 0 0 1 400") == [["SWAP", "-4"]],
       "a pair that cannot fit answers NOROOM to a swap exactly as to a show")

    # row 11: two slots animating at once \u2014 each on its own clock, its own one-or-two images
    ls = lines("S 0 1", "S 1 1", "M 1 0", "W 0 a.jpg 0123456789ab", "W 1 b.jpg fedcba987654", "K 2",
               "X 0 0", "Q o", "O 0", "X 1 1", "Q o", "O 1",
               "A 0 1 1 400", "A 1 0 1 800", "Q o", "O 0", "Q o", "O 1", "D",
               "F 1400000", "O 0", "D", "J 1", "D", "F 1800000", "O 1", "J 1", "D")
    sts = [l for l in ls if l and l[0] == "STATE"]
    ck(field(sts[1], "dslot") == "0" and trans(sts[1]) == [0, 0, 0, 1]
       and field(sts[2], "dslot") == "1" and trans(sts[2]) == [1, 800, 400, 2],
       "slot 0 finished at its 400 ms while slot 1 is mid its 800 \u2014 independent clocks, one pump")
    ck(num(sts[0], "objs") == 4 and trans(sts[0]) == [1, 400, 400, 2] and num(sts[0], "objs_peak") == 4,
       "8 slots x 2 images is the worst case and the peak witness says so: %d live at the joint worst"
       % num(sts[0], "objs_peak"))
    ck(trans(sts[3]) == [0, 0, 0, 1], "and the second one lands, alone, too")

    # row 12: NO_GAL_TRANS=1 \u2014 the escape hatch bites at the promotion, not at the ask
    ls = lines(*prologue(extra=("W 2 c.jpg c23456789ab",)), "X 0 0", "Q o", "O 0",
               "A 0 1 1 400", "Q o", "O 0", "D", "P 0", env={"NO_GAL_TRANS": "1"})
    ck(one(ls, "SWAP") == ["SWAP", "0"] and trans(st_of(ls, 0))[:2] == [0, 0]
       and num(st_of(ls, 0), "objs") == 1,
       "with NO_GAL_TRANS the promotion lands as a cut: no second image, no live marker")
    ck(one(ls, "READY") == ["READY", "1"], "and the bookkeeping that matters is untouched: the pull still promoted")

    # row 14: the debug line carries the animation on the tail the settle's s<i> rides
    ls = lines(*prologue(extra=("W 2 c.jpg c23456789ab",)), "X 0 0", "Q o", "O 0",
               "A 0 1 1 400", "Q o", "O 0", "F 1050000", "R", "F 1400000", "O 0", "R")
    dbgs = [" ".join(l[1:]) for l in ls if l and l[0] == "DBG"]
    ck("t1,350" in dbgs[0],
       "the transition is tellable from /status?full=1 without a logic analyser: %s" % dbgs[0])
    ck(" t" not in dbgs[1], "and no tail once nothing is live: %s" % dbgs[1])

    # row 13 (orb_album_select mid-transition) is step 2's row: the op does not exist yet.
    # Its safety half is already pinned by row 4b \u2014 album_select comes through the same door.

    # ---- gal7-2: the album face. Same gates in the same order, the engine's three
    # refusals mapped to the app's two states, and a select that drops the in-flight
    # pull without ever touching the glass. ------------------------------------------
    ls = lines("I -1", "I 8", "n -1 1 64", "t 8 0", "u -1 0", "v")
    ck(ls[0] == ["ACNT", "-1"] and ls[1] == ["ACNT", "-1"] and ls[2][1] == "-1"
       and ls[3] == ["APHS", "-1"] and ls[4] == ["ASEL", "-1"]
       and ls[5] == ["ABW", "0", "0", "0", "0", "0", "0"],
       "a slot the table cannot name is DENIED at all four album faces, and the engine heard nothing")
    ls = lines("M 0 0", "k 3", "I 0", "n 0 1 64", "v")
    ck(ls[0] == ["ACNT", "-2"] and ls[1][:2] == ["ANM", "-2"] and ls[2][:5] == ["ABW", "0", "0", "0", "0"],
       "no card is NOCARD at the album face too, and nothing reaches the engine: %s" % ls[2])
    ck(lines("k 3", "I 0") == [["ACNT", "3"]],
       "the count rides through unharmed: the engine says three, the app hears three")
    ck(lines("z -1001 -", "n 0 1 64") == [["ANM", "-3", "1", "-"]],
       "NO_ALBUM comes back RANGE, and a refused name leaves the buffer as it found it")
    ck(lines("z -1002 -", "n 0 1 64") == [["ANM", "-3", "1", "-"]],
       "and SMALL wears the same face: a cap too small is refused whole, never cut short")
    ck(lines("z -1000 -", "n 0 1 64") == [["ANM", "-1", "1", "-"]],
       "no engine behind the seam is DENIED here too")
    ck(lines("z 5 Beach", "n 0 1 64") == [["ANM", "5", "0", "Beach"]],
       "a name that fits lands verbatim, and the answer is its byte count")
    ck(lines("z 5 Beach", "n 0 1 5") == [["ANM", "-3", "1", "-"]],
       "four bytes for five letters and a NUL: RANGE at the app's edge, buffer untouched")
    ck(lines("l 7", "t 0 1") == [["APHS", "7"]], "the photo count rides through too")
    ck(lines("y -1001", "u 0 1") == [["ASEL", "-3"]], "select of a slot the table lacks: RANGE")
    ck(lines("y -1000", "u 0 1") == [["ASEL", "-1"]], "select with no engine: DENIED")
    ck(lines("M 1 1", "y -1001", "u 0 9") == [["ASEL", "-2"]],
       "USB owns the disk: NOCARD at the album face, before the select is even tried")
    # the pull: a select drops the in-flight sharp read, keeps the standing frame.
    ls = lines("S 0 1", "W 0 a.jpg 0123456789ab", "K 1", "X 0 0", "y 0", "u 0 0", "D")
    ck(ls[0] == ["SHOW", "0"] and num(ls[2], "abds") == 1,
       "select with a pull in flight abandons exactly that pull")
    ck(num(ls[2], "frees") == 0 and num(ls[2], "dels") == 0,
       "and the glass is none of the select's business: nothing freed, nothing deleted")
    ls = lines("S 0 1", "W 0 a.jpg 0123456789ab", "K 1", "X 0 0", "y -1001", "u 0 9", "D")
    ck(ls[0] == ["SHOW", "0"] and ls[1][1] == "-3" and num(ls[2], "abds") == 0,
       "a select that was refused abandons nothing: the pull in flight stands to its own owner")
    ls = lines("y 0", "u 0 0", "D")
    ck(ls[0] == ["ASEL", "0"] and num(ls[1], "abds") == 0,
       "a select with no pull in flight calls no abandon: there is nothing to drop")

    # ---- §71.3/§71.5: every bind answers from the index only for the app that owns it ----
    every = ("T 1", "X 1 0", "G 1 0", "A 1 0 1 200", "P 1", "N 1 1 1", "I 1", "n 1 0 64",
             "t 1 0", "u 1 0", "g 1", "e")
    def own(ls):
        e = ls[-1]
        return {"owner": e[1], "use": int(e[3]), "last": e[5], "gen": int(e[7]), "rr": int(e[9]),
                "rc": int(e[11]), "ab": [int(x) for x in e[13:17]], "reqs": int(e[18])}
    ls = lines("S 0 1", "M 1 0", "W 0 a.jpg 0123456789ab", "K 2", "T 0", "X 0 0", "g 0", "e")
    o = own(ls)
    ck(ls[0] == ["COUNT", "2"] and ls[1] == ["SHOW", "0"] and ls[2] == ["GEN", "42"]
       and o["owner"] == "aa" and o["use"] == 0,
       "§71: the owner's own binds answer as before, and the engine is never asked to switch")
    ls = lines("w 1 bb", "S 1 1", "M 1 0", "K 2", "T 1", "T 1", "e")
    o = own(ls)
    ck(ls[0] == ["COUNT", "2"] and ls[1] == ["COUNT", "2"] and o["owner"] == "bb"
       and o["use"] == 1 and o["last"] == "bb",
       "§71.5: a photo app on the glass takes the engine at its first bind, once: %s" % o)
    ls = lines("w 1 bb", "S 1 1", "x 0", "M 1 0", "K 2", "W 0 a.jpg 0123456789ab", *every)
    o = own(ls)
    ck(all(l[1] == "-7" for l in ls[:10]) and ls[10] == ["GEN", "0"],
       "§71: a photo app the engine refused (another app's page holds it) hears HIDDEN "
       "everywhere and gen 0: %s" % ls[:11])
    ck(o["owner"] == "aa" and o["rr"] == 0 and o["rc"] == 0 and o["ab"] == [0, 0, 0, 0]
       and o["reqs"] == 0 and o["gen"] == 0,
       "§71: and no engine reader was reached for it (%s)" % o)
    ls = lines("w 1 bb", "S 1 0", "M 1 0", "K 2", "W 0 a.jpg 0123456789ab", *every)
    o = own(ls)
    ck(all(l[1] == "-7" for l in ls[:10]) and ls[10] == ["GEN", "0"] and o["use"] == 0
       and o["owner"] == "aa",
       "§71: a photo app off the glass that does not own the index hears HIDDEN and gen 0, "
       "and asks no switch: %s" % ls[:11])
    ck(o["rr"] == 0 and o["rc"] == 0 and o["ab"] == [0, 0, 0, 0] and o["reqs"] == 0
       and o["gen"] == 0,
       "§71: and its calls touched nothing of the engine, its album select included (%s)" % o)
    ls = lines("w 1 -", "S 1 1", "M 1 0", "K 2", "W 0 a.jpg 0123456789ab", *every)
    o = own(ls)
    ck(all(l[1] == "-1" for l in ls[:10]) and ls[10] == ["GEN", "0"] and o["use"] == 0
       and o["rr"] == 0 and o["rc"] == 0 and o["ab"] == [0, 0, 0, 0] and o["reqs"] == 0,
       "§71: a slot with no app behind it is DENIED everywhere and nothing is called: %s" % ls[:11])
    return fails

# ---- the surface pins (gal2-4; design §8, spec Contract 5; gal6 adds the glance) -------
# The six imports ARE the frozen ABI, and none of them is reachable from the compiled
# fake above: the thunks need wasm3, the revoke line needs the broker, and the SDK header
# is compiled by apps, never by the firmware. So the whole surface — wasm table, gate
# macro, SDK declarations, the broker's revoke drop and its host stub, the README row —
# is linted on the shipped TEXT, the way host_orbapp_test.py reads orbapp.py. Every rule
# here has a mutant below: a pin nothing tried to break is a comment.

SHIPPED = {
    "wasm": os.path.join(ROOT, "main", "app", "orb_app_wasm.c"),
    "svc": os.path.join(ROOT, "main", "app", "orb_svc.c"),
    "sdkh": os.path.join(ROOT, "apps", "sdk", "orb.h"),
    "svct": os.path.join(ROOT, "tools", "host_svc_test.py"),
    "readme": os.path.join(ROOT, "apps", "README.md"),
    "viewer": os.path.join(ROOT, "main", "gallery", "orb_photos.c"),
    "install": os.path.join(ROOT, "main", "app", "orb_app_install.c"),
}
# name -> the sig the spec freezes (in this spelling binds.json and the app's link agree)
PHOTO_SIGS = {"count": "i()", "gen": "i()", "show": "i(i)", "glance": "i(i)", "swap": "i(iii)",
              "ready": "i()", "nudge": "i(ii)"}
# the eight numbers design §3's table states (as amended by §13.1's HIDDEN), mirrored
# by the SDK header and the service header alike
PHOTO_STATES = {"OK": 0, "DENIED": -1, "NOCARD": -2, "RANGE": -3, "NOROOM": -4,
                "NONE": -5, "LOADING": -6, "HIDDEN": -7}
# gal7 §1.2: the transition's offer, spelled the same in both headers
PHOTO_TRANS = {"NONE": 0, "BLEND": 1, "SLIDE_L": 2, "SLIDE_R": 3, "ZOOM": 4,
               "MS_MIN": 80, "MS_MAX": 1500}


def load_shipped():
    out = {}
    for k, p in SHIPPED.items():
        if not os.path.exists(p):
            raise SystemExit("missing " + p + " — the surface pins have no fallback")
        out[k] = open(p, encoding="utf-8").read()
    out["photosh"] = open(HDR, encoding="utf-8").read()
    return out


def imp_body(text, name):
    """One m3ApiRawFunction body as shipped (up to its brace at column 0), or None."""
    m = re.search(r"m3ApiRawFunction\(" + name + r"\)\s*(?:/\*[^\n]*\n)?\{(.*?)\n\}", text, re.S)
    return m.group(1) if m else None


def sdk_sig(text, name):
    """The m3 sig apps/sdk/orb.h's declaration states: i32 out, one i per int32_t in."""
    m = re.search(r'ORB_IMPORT\("photo_%s"\)\s+int32_t\s+orb_photo_%s\(([^)]*)\)' % (name, name),
                  text)
    if not m:
        return None
    a = m.group(1).strip()
    if a in ("", "void"):
        return "i()"
    return "i(" + "".join("i" if p.strip().startswith("int32_t") else "?"
                          for p in a.split(",")) + ")"


def table_sig(text, name):
    """The sig the s_binds row carries, with its fn name (orbsdk.py reads the same shape)."""
    m = re.search(r'\{\s*"orb",\s*"photo_%s",\s*"([^"]+)",\s*(\w+)\s*\}' % name, text)
    return (m.group(1), m.group(2)) if m else (None, None)


def states(text, prefix):
    """Every `prefixNAME = n` in a header, as a dict (the two twins must agree)."""
    return {m.group(1): int(m.group(2))
            for m in re.finditer(prefix + r"(\w+)\s*=\s*(-?\d+)", text)}


def surface(t, quiet=False, run_binds=True):
    """The pins, on the shipped texts. Answers the failure count (0 = the surface holds)."""
    fails = 0

    def want(cond, why):
        nonlocal fails
        if cond:
            if not quiet:
                print("ok    surface: " + why)
            return
        fails += 1
        if not quiet:
            print("FAIL  surface: " + why)

    # gal8 (Gold, 2026-11-20): an OBJECT transform (style transform_scale/rotation) is drawn
    # through a layer the object's size out of LVGL's 24 KB heap, which a 466 px photo never
    # gets: the zoom drew nothing for a year of milliseconds. Scale the image, never the object.
    want(not re.search(r"lv_obj_set_style_transform_(scale|rotation|skew)", t["viewer"]),
         "the viewer never uses an object transform (a full-size layer LVGL's heap cannot hold)")

    for name, sig in sorted(PHOTO_SIGS.items()):
        body = imp_body(t["wasm"], "imp_photo_" + name)
        if body is None:
            want(False, "imp_photo_%s is gone from orb_app_wasm.c" % name)
            continue
        want("CALLER()" in body, "imp_photo_%s resolves its caller" % name)
        gate = body.find("PHOTO_GATE(")
        call = re.search(r"orb_photos_(?:count|show|glance|swap|ready|nudge|gen)\s*\(", body)
        want(gate >= 0, "imp_photo_%s has PHOTO_GATE" % name)
        want(call is not None, "imp_photo_%s calls its one service" % name)
        want(gate >= 0 and call is not None and gate < call.start(),
             "imp_photo_%s gates before it reaches the service" % name)
        want("PHOTO_GATE(ORB_PHOTOS_DENIED)" in body,
             "imp_photo_%s refuses with ORB_PHOTOS_DENIED" % name)
        for no in ("m3ApiGetArgMem", "m3ApiCopyMemcpy", "m3ApiWriteMem"):
            want(no not in body,
                 "imp_photo_%s crosses no guest memory (%s absent): the i32s are the whole "
                 "audit surface" % (name, no))
        row_sig, fn = table_sig(t["wasm"], name)
        want(row_sig == sig and fn == "imp_photo_" + name,
             's_binds row "photo_%s" is {%s, %s}, the frozen {%s, imp_photo_%s}'
             % (name, row_sig, fn, sig, name))
        want(sdk_sig(t["sdkh"], name) == sig,
             "apps/sdk/orb.h declares orb_photo_%s with the sig the table binds (%s)"
             % (name, sig))

    # gal7-2 §2.3: the four album imports. Same audit surface as the photos' seven:
    # the gate before the one service call, frozen sigs in table and SDK alike, no
    # guest memory anywhere except album_name's one checked buffer.
    album_sigs = {"album_count": "i()", "album_name": "i(iii)",
                  "album_photos": "i(i)", "album_select": "i(i)"}

    def album_sdk_sig(text, name):
        m = re.search(r'ORB_IMPORT\("' + name + r'"\)\s+int32_t\s+orb_' + name +
                      r'\(([^)]*)\)', text)
        if not m:
            return None
        a = m.group(1).strip()
        if a in ("", "void"):
            return "i()"
        return "i(" + "".join("i" if p.strip().startswith(("int32_t", "char *")) else "?"
                              for p in a.split(",")) + ")"

    for name, sig in sorted(album_sigs.items()):
        body = imp_body(t["wasm"], "imp_" + name)
        if body is None:
            want(False, "imp_%s is gone from orb_app_wasm.c" % name)
            continue
        want("CALLER()" in body, "imp_%s resolves its caller" % name)
        gate = body.find("PHOTO_GATE(")
        call = re.search(r"orb_photos_" + name + r"\s*\(", body)
        want(gate >= 0 and call is not None and gate < call.start(),
             "imp_%s gates before it reaches the service" % name)
        m = re.search(r'\{\s*"orb",\s*"' + name + r'",\s*"([^"]+)",\s*(\w+)\s*\}', t["wasm"])
        want(m is not None and m.group(1) == sig and m.group(2) == "imp_" + name,
             's_binds row "%s" is the frozen {%s, imp_%s} the app links against'
             % (name, sig, name))
        want(album_sdk_sig(t["sdkh"], name) == sig,
             "apps/sdk/orb.h declares orb_%s with the sig the table binds (%s)" % (name, sig))
    nb = imp_body(t["wasm"], "imp_album_name")
    if nb:
        want("m3ApiGetArgMem" in nb and "m3ApiCheckMem" in nb,
             "imp_album_name measures the guest buffer with m3ApiCheckMem before a byte moves")
    for name in ("album_count", "album_photos", "album_select"):
        body = imp_body(t["wasm"], "imp_" + name) or ""
        for no in ("m3ApiGetArgMem", "m3ApiCopyMemcpy", "m3ApiWriteMem"):
            want(no not in body,
                 "imp_%s crosses no guest memory (%s absent): the i32 is the whole audit"
                 % (name, no))
    ablock = re.search(r"/\* ---- a photo app's albums(.*?)\n/\* ---- ", t["sdkh"], re.S)
    want(ablock is not None, "apps/sdk/orb.h has the albums block the imports live in")
    if ablock:
        anames = re.findall(r'ORB_IMPORT\("(album_\w+)"\)', ablock.group(1))
        want(sorted(anames) == sorted(album_sigs),
             "the albums block declares exactly the four album imports, no stray seam: %s"
             % ",".join(sorted(anames)))

    # the gate's other half: a refusal drops the standing thing (design §2, ruling 19)
    g = re.search(r"#define PHOTO_GATE\(fail\)(.*?)\}", t["wasm"], re.S)
    want(g is not None, "PHOTO_GATE is in orb_app_wasm.c")
    if g:
        d = g.group(1)
        want("orb_grant_ok(s->app, CAP_PHOTOS)" in d, "PHOTO_GATE checks CAP_PHOTOS")
        want("orb_photos_release(slot_index(s))" in d
             and d.index("orb_photos_release(slot_index(s))") < d.index("m3ApiReturn(fail)"),
             "PHOTO_GATE releases the planes before it returns: a revoked cap leaves no "
             "868 KB standing on the glass")

    # the state twins: orb.h's app-facing numbers are orb_photos.h's numbers
    want(states(t["sdkh"], r"ORB_PHOTOS_") == PHOTO_STATES,
         "apps/sdk/orb.h states design §3's eight numbers")
    want(states(t["photosh"], r"ORB_PHOTOS_") == PHOTO_STATES,
         "main/gallery/orb_photos.h states the same eight numbers as the SDK")

    # gal7 §1.2: the transition's offer, the same seven numbers in both headers, and the
    # swap's declaration beside them (the OS's offer is the ABI; a drifted bound is a
    # different offer).
    def trans_consts(text):
        return {m.group(1): int(m.group(2)) for m in re.finditer(
            r"#define\s+ORB_PHOTO_TRANS_(\w+)\s+(\d+)", text)}
    want(trans_consts(t["sdkh"]) == PHOTO_TRANS,
         "apps/sdk/orb.h offers the five kinds and the two ms bounds, at their §1.2 numbers")
    want(trans_consts(t["photosh"]) == PHOTO_TRANS,
         "main/gallery/orb_photos.h mirrors the same seven transition numbers as the SDK")
    want(re.search(r"int32_t\s+orb_photos_swap\s*\(\s*int\s+\w+\s*,\s*int32_t\s+i\s*,"
                   r"\s*int32_t\s+kind\s*,\s*int32_t\s+ms\s*\)\s*;", t["photosh"]) is not None,
         "main/gallery/orb_photos.h declares orb_photos_swap(slot, i, kind, ms) — the service "
         "owns the mechanism, the import is its front")

    # gal6 §3: the block IS the ABI — every photo import, no more and no less (gal7 adds
    # swap: seven), and the quick
    # look's own row carries the window the OS owns (an app that reads the number off a comment
    # and starts a timer of its own is the thing the import exists to prevent)
    block = re.search(r"/\* ---- the gallery's photos(.*?)\n/\* ---- ", t["sdkh"], re.S)
    want(block is not None, "apps/sdk/orb.h has the photos block the imports live in")
    if block:
        names = re.findall(r'ORB_IMPORT\("(photo_\w+)"\)', block.group(1))
        want(sorted(names) == sorted("photo_" + k for k in PHOTO_SIGS),
             "apps/sdk/orb.h's photos block declares exactly the %d imports, no stray seam: %s"
             % (len(PHOTO_SIGS), ",".join(sorted(names))))
        btxt = block.group(1)
        gi = btxt.find('ORB_IMPORT("photo_glance")')
        want(gi >= 0 and re.search(r"ORB_PHOTO_SETTLE_MS|300 ms",
                                   btxt[max(0, gi - 700):gi + 400]) is not None,
             "orb.h's photo_glance row names the settle window it is promising (the number is "
             "the OS's, never the app's to guess)")
    want(re.search(r"#define\s+ORB_PHOTO_SETTLE_MS\s+300\b", t["photosh"]) is not None,
         "main/gallery/orb_photos.h defines ORB_PHOTO_SETTLE_MS as 300, the one spelling the "
         "settle machine and the SDK doc share")
    want(re.search(r"uint64_t\s+orb_photos_uptime_us\s*\(\s*void\s*\)\s*;", t["photosh"]) is not None,
         "main/gallery/orb_photos.h declares the settle's clock as a seam, the same shape the "
         "glass report has, so the module reaches no driver of its own")

    # owner ruling 2026-12-02 (v1.9.16 bench 29): permissions are shown, never switched, so
    # the photos cap has no owner switch to drop the planes on; the planes go with the app
    # (suspend, uninstall), and the broker no longer reaches for the gallery at all.
    want("orb_svc_set_grant" not in t["svc"] and "orb_photos_release(" not in t["svc"],
         "orb_svc.c has no owner switch to revoke the photos cap with (shown, never switched)")
    # §71.3: no thunk serves the engine's own generation any more; photo_gen is scoped
    want(not re.search(r"\borb_photo_gen\s*\(", t["wasm"]),
         "orb_app_wasm.c calls orb_photo_gen nowhere: photo_gen answers through orb_photos_gen")
    # §71.5: the glass take, guarded so the per-tick cost is a mask test and one strcmp
    ws = re.search(r"static void wasm_service\(orb_app_t \*app\)\n\{[\s\S]*?\n\}", t["wasm"])
    wb = ws.group(0) if ws else ""
    want(re.search(r"if \(s->on_glass && \(orb_svc_grants\(app\) & \(1u << CAP_PHOTOS\)\) &&\s*"
                   r"!orb_photo_owner_is\(app->slug\)\)\s*\(void\)orb_photo_use\(app->slug\);", wb)
         is not None and "orb_grant_ok" not in wb,
         "wasm_service takes the engine for a photo app on the glass, behind the mask test and "
         "the owner test, never orb_grant_ok")
    ui = re.search(r"esp_err_t orb_app_uninstall\([^)]*\)\n\{[\s\S]*?\n\}", t["install"])
    ub = ui.group(0) if ui else ""
    want("    orb_photo_forget(slug);" in ub and ub.find("    orb_photo_forget(slug);") <
         ub.find("card_remove_on_lvgl(slug)"),
         "orb_app_uninstall lets the photo engine go (§71.6) before the row is removed")
    want("answer (photo_gen answers 0) while the photo index belongs to another photo" in t["sdkh"],
         "orb.h's HIDDEN row says a photo app that does not own the index hears HIDDEN (§71.3)")
    want(re.search(r"const char \*orb_photos_slot_slug\(int slot\)\n\{\n\s*if \(slot < 0 \|\| "
                   r"slot >= WASM_N_SLOTS \|\| s_slot\[slot\]\.app == NULL\) return NULL;", t["wasm"])
         is not None, "orb_app_wasm.c answers the slot-slug seam from the slot's own row, NULL when empty")
    want(re.search(r"void orb_photos_release\(int \w+\)\s*\{\s*g_photos_release_slot = \w+;\s*\}",
                   t["svct"]) is not None,
         "host_svc_test.py holds the orb_photos_release stub that records its slot — the "
         "revoke line above has no behaviour check behind it without it")

    # what an app author reads: the caps row, and the row that names the five calls
    want(re.search(r"\|\s*`caps`\s*\|[^|]*`photos`", t["readme"]) is not None,
         "apps/README.md's caps row lists `photos`")
    row = re.search(r"^\| the gallery's photos \|.*$", t["readme"], re.M)
    want(row is not None, "apps/README.md's capability table has its photos row")
    if row:
        for name in sorted(PHOTO_SIGS):
            want("orb_photo_" + name in row.group(0),
                 "apps/README.md's photos row names orb_photo_%s" % name)
        want(re.search(r"\|\s*`photos`[;|]", row.group(0)) is not None,
             "apps/README.md's photos row is under the photos cap")
        want("the photos are on the computer" in row.group(0)
             and "NOROOM" in row.group(0),
             "apps/README.md's photos row says what to draw with no card and that NOROOM "
             "is a retry")
        for aname in ("orb_album_count", "orb_album_name", "orb_album_photos",
                      "orb_album_select"):
            want(aname in row.group(0),
                 "apps/README.md's photos row names %s: the albums ride the same cap and "
                 "the same table row" % aname)
    want(re.search(r"- \*\*Albums are folders, one level deep", t["readme"]) is not None,
         "apps/README.md's gallery section states the one-level folder rule the four "
         "imports answer for")

    # the generated file is the firmware's (the same call make check-apps makes)
    if run_binds:
        r = subprocess.run([sys.executable, os.path.join(ROOT, "apps", "sdk", "orbsdk.py"),
                            "binds"], capture_output=True, text=True)
        want(r.returncode == 0,
             "apps/sdk/binds.json is the firmware's own"
             + (" — " + (r.stdout + r.stderr).strip().splitlines()[-1]
                if (r.stdout + r.stderr).strip() else ""))
    return fails


# ---- the surface mutants ------------------------------------------------------
# String mutants of the texts the pins above lint, the host_orbapp_test.py pattern: a
# pin nobody tried to break is a comment. Four entries here (desc, target, old, new)
# instead of three: the target names which shipped text to mutate. The revoke line's
# BEHAVIOUR is proven separately by tools/host_svc_test.py's check (Contract 2); the
# mutant here is that the shipped text still holds the line at all.
TEXT_MUTATIONS = [
    ("the zoom goes back to the object's transform style (the layer that never comes)", "viewer",
     "        lv_image_set_scale(p->img2, ZOOM_FROM);",
     "        lv_obj_set_style_transform_scale_x(p->img2, ZOOM_FROM, LV_PART_MAIN);"),
    ("the cap gate moved after the service call", "wasm",
     "    PHOTO_GATE(ORB_PHOTOS_DENIED);\n    m3ApiReturn(orb_photos_count(slot_index(s)));",
     "    m3ApiReturn(orb_photos_count(slot_index(s)));\n    PHOTO_GATE(ORB_PHOTOS_DENIED);"),
    ("the refusal stopped dropping the planes", "wasm",
     "orb_photos_release(slot_index(s)); m3ApiReturn(fail); }",
     "m3ApiReturn(fail); }"),
    ("a bind row lost its name to a rename", "wasm",
     '{ "orb", "photo_ready",   "i()",       imp_photo_ready },',
     '{ "orb", "photo_index",   "i()",       imp_photo_ready },'),
    ("the SDK widened photo_show's frozen sig", "sdkh",
     'ORB_IMPORT("photo_show")  int32_t orb_photo_show(int32_t i);',
     'ORB_IMPORT("photo_show")  int32_t orb_photo_show(int32_t i, int32_t j);'),
    ("an SDK state number drifted", "sdkh",
     "ORB_PHOTOS_NONE = -5,", "ORB_PHOTOS_NONE = -15,"),
    ("the service header renamed a state", "photosh",
     "ORB_PHOTOS_LOADING = -6,", "ORB_PHOTOS_LOADING = -7,"),
    ("the owner's photos revoke drops nothing", "svc",
     "            orb_photos_release(a->flash_slot);\n            orb_photo_forget(a->slug);",
     "            orb_photo_forget(a->slug);"),
    ("§71.6: the photos revoke keeps the engine on the app's tree", "svc",
     "            orb_photo_forget(a->slug);      /* §71.6", "            /* §71.6"),
    ("§71.6: uninstall leaves the engine on the removed app's tree", "install",
     "    orb_photo_forget(slug);            /* §71.6", "    /* §71.6"),
    ("§71.3: photo_gen reads the engine's generation for any app again", "wasm",
     "    m3ApiReturn(orb_photos_gen(slot_index(s)));", "    m3ApiReturn((int32_t)orb_photo_gen());"),
    ("§71.5: the glass take loses its owner test (a use every tick)", "wasm",
     "&&\n            !orb_photo_owner_is(app->slug))\n            (void)orb_photo_use(app->slug);",
     ")\n            (void)orb_photo_use(app->slug);"),
    ("§71.3: the SDK forgets the HIDDEN answer for another app's index", "sdkh",
     "answer (photo_gen answers 0) while the photo index belongs to another photo",
     "answer while the photo index is someone else's"),
    ("the broker's revoke check lost its stub", "svct",
     "void orb_photos_release(int s) { g_photos_release_slot = s; }",
     "void orb_photos_release(int s) { (void)s; }"),
    ("the SDK widened photo_glance's sig", "sdkh",
     'ORB_IMPORT("photo_glance") int32_t orb_photo_glance(int32_t i);',
     'ORB_IMPORT("photo_glance") int32_t orb_photo_glance(int32_t i, int32_t j);'),
    ("the bind table renamed the glance", "wasm",
     '{ "orb", "photo_glance",  "i(i)",      imp_photo_glance },',
     '{ "orb", "photo_glint",   "i(i)",      imp_photo_glance },'),
    # ---- gal7-1: the swap's own surface, each pin with the mutant that names it ----
    ("the bind table renamed the swap", "wasm",
     '{ "orb", "photo_swap",    "i(iii)",    imp_photo_swap },',
     '{ "orb", "photo_morph",   "i(iii)",    imp_photo_swap },'),
    ("the swap row lied about its sig", "wasm",
     '{ "orb", "photo_swap",    "i(iii)",    imp_photo_swap },',
     '{ "orb", "photo_swap",    "i(ii)",     imp_photo_swap },'),
    ("the SDK narrowed photo_swap's args", "sdkh",
     'ORB_IMPORT("photo_swap") int32_t orb_photo_swap(int32_t i, int32_t kind, int32_t ms);',
     'ORB_IMPORT("photo_swap") int32_t orb_photo_swap(int32_t i, int32_t kind);'),
    ("the transition's ceiling widened past the offer", "photosh",
     "#define ORB_PHOTO_TRANS_MS_MAX   1500",
     "#define ORB_PHOTO_TRANS_MS_MAX   5000"),
    ("the SDK's kind list grew a sixth kind", "sdkh",
     "#define ORB_PHOTO_TRANS_ZOOM     4",
     "#define ORB_PHOTO_TRANS_ZOOM     6"),
    ("the settle window stopped being 300 ms", "photosh",
     "#define ORB_PHOTO_SETTLE_MS 300",
     "#define ORB_PHOTO_SETTLE_MS 3000"),
    ("the README's row stopped naming the calls", "readme",
     "| the gallery's photos | `orb_photo_count`, `orb_photo_gen`, `orb_photo_show`, "
     "`orb_photo_glance`, `orb_photo_swap`, `orb_photo_ready`, `orb_photo_nudge`",
     "| the gallery's photos | `orb_photo_*`"),
    # ---- gal7-2: the four album imports, pinned the same way the photos' seven are ----
    ("the bind table renamed the select", "wasm",
     '{ "orb", "album_select",  "i(i)",      imp_album_select },',
     '{ "orb", "album_chosen",  "i(i)",      imp_album_select },'),
    ("the album_name row lied about its sig", "wasm",
     '{ "orb", "album_name",    "i(iii)",    imp_album_name },',
     '{ "orb", "album_name",    "i(ii)",     imp_album_name },'),
    ("the SDK widened album_photos' arg list", "sdkh",
     'ORB_IMPORT("album_photos") int32_t orb_album_photos(int32_t i);',
     'ORB_IMPORT("album_photos") int32_t orb_album_photos(int32_t i, int32_t j);'),
    ("the albums block grew a fifth seam", "sdkh",
     'ORB_IMPORT("album_count")  int32_t orb_album_count(void);',
     'ORB_IMPORT("albums_count") int32_t orb_album_count(void);'),
    ("the import stopped checking the guest buffer's length", "wasm",
     "    m3ApiCheckMem(buf, (uint32_t)cap);\n",
     ""),
    ("the README's row lost the albums' names", "readme",
     "`, `orb_album_count`, `orb_album_name`, `orb_album_photos`, `orb_album_select`",
     ""),
    ("the README stopped saying the albums are folders", "readme",
     "- **Albums are folders, one level deep",
     "- **Albums are a UI concept"),
]


MUTATIONS[:] = [
    # §71.3/§71.5: the scope step, each door that must carry it, and its four rules
    ("§71: count answers another app's index (the scope step gone from count)",
     "    if ((r = scope(slot)) != ORB_PHOTOS_OK) goto out;\n    if ((r = card_gate()) != ORB_PHOTOS_OK) goto out;\n"
     "    r = orb_photo_ready_count();",
     "    if ((r = card_gate()) != ORB_PHOTOS_OK) goto out;\n    r = orb_photo_ready_count();"),
    ("§71: show reads another app's index (the scope step gone from show)",
     "    trans_finish(slot, p, 1);\n    if ((r = scope(slot)) != ORB_PHOTOS_OK) goto out;\n"
     "    // the live glass seam",
     "    trans_finish(slot, p, 1);\n    // the live glass seam"),
    ("§71: album_name reads another app's albums (the scope step gone from album_name)",
     "    if ((r = scope(slot)) != ORB_PHOTOS_OK) goto out;\n    if ((r = card_gate()) != ORB_PHOTOS_OK) goto out;\n"
     "    r = orb_photo_album_name(i, buf, cap);",
     "    if ((r = card_gate()) != ORB_PHOTOS_OK) goto out;\n    r = orb_photo_album_name(i, buf, cap);"),
    ("§71: gen answers the engine's generation to any app (the scope step gone from gen)",
     "    if (slot >= 0 && slot < ORB_APP_CAP && scope(slot) == ORB_PHOTOS_OK)\n        r = (int32_t)orb_photo_gen();",
     "    if (slot >= 0 && slot < ORB_APP_CAP)\n        r = (int32_t)orb_photo_gen();"),
    ("§71: gen reads the engine for a non-owner after the scope ran",
     "    if (slot >= 0 && slot < ORB_APP_CAP && scope(slot) == ORB_PHOTOS_OK)\n        r = (int32_t)orb_photo_gen();",
     "    if (slot >= 0 && slot < ORB_APP_CAP) { (void)scope(slot); r = (int32_t)orb_photo_gen(); }"),
    ("§71.5: the on-glass test inverted (an app off the glass takes the engine)",
     "    if (!orb_photos_on_glass(slot)) return ORB_PHOTOS_HIDDEN;\n    return orb_photo_use(slug)",
     "    if (orb_photos_on_glass(slot)) return ORB_PHOTOS_HIDDEN;\n    return orb_photo_use(slug)"),
    ("§71.5: a refused use read as granted",
     "    return orb_photo_use(slug) ? ORB_PHOTOS_OK : ORB_PHOTOS_HIDDEN;",
     "    (void)orb_photo_use(slug);\n    return ORB_PHOTOS_OK;"),
    ("§71.3: an empty slot is let through the scope step",
     "    if (slug == NULL) return ORB_PHOTOS_DENIED;\n", ""),
    # the amendments are gates: remove them and the checks must scream
    ("HIDDEN gate removed from show()",
     "    // the live glass seam comes first (design \u00a713.1): off glass costs nothing\n"
     "    if (!orb_photos_on_glass(slot)) { r = ORB_PHOTOS_HIDDEN; goto out; }",
     "    if (0) { r = ORB_PHOTOS_HIDDEN; goto out; }"),
    ("card gate demoted below the row gate",
     "    // the live glass seam comes first (design \u00a713.1): off glass costs nothing\n"
     "    if (!orb_photos_on_glass(slot)) { r = ORB_PHOTOS_HIDDEN; goto out; }\n"
     "    if ((r = card_gate()) != ORB_PHOTOS_OK) goto out;\n    gal_row_t row;\n"
     "    if (!orb_photo_ready_row(i, &row)) { r = ORB_PHOTOS_RANGE; goto out; }",
     "    // the live glass seam comes first (design \u00a713.1): off glass costs nothing\n"
     "    if (!orb_photos_on_glass(slot)) { r = ORB_PHOTOS_HIDDEN; goto out; }\n"
     "    gal_row_t row;\n"
     "    if (!orb_photo_ready_row(i, &row)) { r = ORB_PHOTOS_RANGE; goto out; }\n"
     "    if ((r = card_gate()) != ORB_PHOTOS_OK) goto out;"),
    # the clamp is two pixels, not three, and it bites on both ends
    ("nudge ceiling widened", "#define NUDGE_MAX 2", "#define NUDGE_MAX 3"),
    ("nudge floor dropped",
     "    if (dy > NUDGE_MAX) dy = NUDGE_MAX; else if (dy < -NUDGE_MAX) dy = -NUDGE_MAX;",
     "    if (dy > NUDGE_MAX) dy = NUDGE_MAX;"),
    # the offset must survive a swap and die at release
    ("swap drops the stored offset",
     "    lv_obj_align(p->img, LV_ALIGN_CENTER, p->dx, p->dy);\n}",
     "}"),
    ("release keeps the nudge", "    p->dx = p->dy = 0;            // the nudge is per-show-session too", "    ;"),
    # only OK adopts the shown card
    ("OK no longer adopts the shown card",
     "        p->shown_idx = p->pull_idx;\n",
     ""),
    # FAIL keeps the shown card standing
    ("FAIL destroys the shown card's state",
     "        p->pull_idx = -1;\n        break;\n    case ORB_PHOTO_PLANE_BUSY:",
     "        p->shown_idx = -1;\n        p->pull_idx = -1;\n        break;\n    case ORB_PHOTO_PLANE_BUSY:"),
    # two-or-zero, and NOROOM asks for room
    ("NOROOM leaks its first half",
     "    if (!p->plane[0] || !p->plane[1]) {\n        pair_free(p);",
     "    if (!p->plane[0] || !p->plane[1]) {\n        ;"),
    ("NOROOM forgets to ask for room",
     "        orb_app_want_room();          // pool squeeze: reclaim may free it up",
     "            ;"),
    ("NOROOM keeps a permanent stamp",
     "    p->refused = false;\n    p->plane[0] = orb_glass_alloc(ORB_PHOTOS_PLANE_ALLOC);",
     "    p->plane[0] = orb_glass_alloc(ORB_PHOTOS_PLANE_ALLOC);"),
    ("NOROOM reported while a shown card stands",
     "    if (p->refused) { r = ORB_PHOTOS_NOROOM; goto out; }",
     "    if (p->refused || pair_held(p)) { r = ORB_PHOTOS_NOROOM; goto out; }"),
    # a shown card is already shown
    ("repeat show re-posts anyway",
     "    if (up_is(p, i, &row) && p->img && !p->soft) {\n        // ruling 14:", "    if (0) {\n        // ruling 14:"),
    # the orphan rule (design §5): every door orphans a pair with a read in flight, the
    # reap waits for the worker's last word, an orphan is never re-used or shown, and a
    # released slot's orphan is swept by any slot's service
    ("every door frees while the worker may still write (the gal2 review's bug)",
     "    if (p->pull_idx >= 0 && pair_held(p)) {\n        p->orphan = true;",
     "    if (0) {\n        p->orphan = true;"),
    ("ABANDON reaps too early",
     "        if (st == ORB_PHOTO_PLANE_BUSY || st == ORB_PHOTO_PLANE_ABANDON) return false;",
     "        if (st == ORB_PHOTO_PLANE_BUSY) return false;"),
    ("BUSY reaps too early",
     "        if (st == ORB_PHOTO_PLANE_BUSY || st == ORB_PHOTO_PLANE_ABANDON) return false;",
     "        if (st == ORB_PHOTO_PLANE_ABANDON) return false;"),
    ("the job's end never reaps the orphan",
     "        if (st == ORB_PHOTO_PLANE_BUSY || st == ORB_PHOTO_PLANE_ABANDON) return false;",
     "        if (st == st) return false;"),
    ("show() re-uses a draining orphan",
     "    if (!orphan_reap(slot, p)) { p->refused = true; r = ORB_PHOTOS_NOROOM; goto out; }\n\n    if (!pair_get(p))",
     "    if (0) { p->refused = true; r = ORB_PHOTOS_NOROOM; goto out; }\n\n    if (!pair_get(p))"),
    ("the sweep skips released slots",
     "    for (int k = 0; k < ORB_APP_CAP; k++)\n        if (S[k].orphan) orphan_reap(k, &S[k]);",
     "    if (p->orphan) orphan_reap(slot, p);"),
    ("the settle counts from the click (it fires while the quick read still queues)",
     "    p->settle_us = 0;                     // the quick look LANDS",
     "    p->settle_us = uptime_us() + (uint64_t)ORB_PHOTO_SETTLE_MS * 1000ull; // the quick look LANDS"),
    ("a landed quick look is not marked soft (its sharp read is never owed)",
     "        p->soft = p->quick;", "        p->soft = false;"),
    ("settle_fire takes a soft look for the sharp one up",
     "    if (up_is(p, i, &row) && p->img && !p->soft) return;",
     "    if (up_is(p, i, &row) && p->img) return;"),
    ("an index is taken for the card's identity again (the album-switch stall)",
     "    return p->shown_idx == i && strcmp(p->shown_key, row->key) == 0;",
     "    return (void)row, p->shown_idx == i;"),
    ("a landed card's key is never recorded",
     "        memcpy(p->shown_key, p->key, sizeof p->shown_key);",
     "        (void)0;"),
    ("show() of the soft card is ruling 14's nothing",
     "    if (up_is(p, i, &row) && p->img && !p->soft) {\n        // ruling 14",
     "    if (up_is(p, i, &row) && p->img) {\n        // ruling 14"),
    ("ruling 28 revised: a page in use closes the viewer's door again",
     "    // the live glass seam comes first (design \u00a713.1): off glass costs nothing\n"
     "    if (!orb_photos_on_glass(slot)) { r = ORB_PHOTOS_HIDDEN; goto out; }\n"
     "    if ((r = card_gate()) != ORB_PHOTOS_OK) goto out;",
     "    // the live glass seam comes first (design \u00a713.1): off glass costs nothing\n"
     "    if (!orb_photos_on_glass(slot)) { r = ORB_PHOTOS_HIDDEN; goto out; }\n"
     "    if (orb_photo_page_live()) { r = ORB_PHOTOS_OK; goto out; }\n"
     "    if ((r = card_gate()) != ORB_PHOTOS_OK) goto out;"),
    ("a BUSY pass clears the pull (falls to the FREE arm)",
     "    case ORB_PHOTO_PLANE_BUSY:\n", "    case 99:\n"),
    ("ready() says LOADING for an orphan",
     "    if (p->pull_idx >= 0 && !p->orphan) { r = ORB_PHOTOS_LOADING; goto out; }",
     "    if (p->pull_idx >= 0) { r = ORB_PHOTOS_LOADING; goto out; }"),
    # ready()'s precedence
    ("ready() reports a shown card while off glass",
     "    if (!orb_photos_on_glass(slot)) { r = ORB_PHOTOS_HIDDEN; goto out; }\n    if ((r = card_gate()) != ORB_PHOTOS_OK) goto out;\n    if (p->shown_idx >= 0) { r = p->shown_idx; goto out; }",
     "    if (p->shown_idx >= 0) { r = p->shown_idx; goto out; }\n    if (!orb_photos_on_glass(slot)) { r = ORB_PHOTOS_HIDDEN; goto out; }\n    if ((r = card_gate()) != ORB_PHOTOS_OK) goto out;"),
    # the service's silence while idle
    ("service polls idle slots (and forgets why)",
     "    if (p->pull_idx < 0 || p->orphan) { unlock(); return; }",
     "    if (p->orphan) { unlock(); return; }"),
    # unbind must not touch the dying page's objects
    ("unbind deletes the page's image",
     "    p->img = NULL;\n    p->img2 = NULL;\n    unlock();\n    orb_photos_release(slot);",
     "    img_destroy(p);\n    p->img2 = NULL;\n    unlock();\n    orb_photos_release(slot);"),
    # ---- the glance and its settle (gal6 §3): each rule has the mutant that names it ----
    ("service ignores the settle's deadline altogether",
     "    if (p->settle_idx >= 0 && p->settle_us != 0 && uptime_us() >= p->settle_us) settle_fire(slot, p);",
     "    if (p->settle_idx >= 0 && 0) settle_fire(slot, p);"),
    ("the settle window is ignored: it fires the instant the glance lands",
     "    if (p->settle_idx >= 0 && p->settle_us != 0 && uptime_us() >= p->settle_us) settle_fire(slot, p);",
     "    if (p->settle_idx >= 0 && p->settle_us != 0) settle_fire(slot, p);"),
    ("the settle never comes due",
     "    if (p->settle_idx >= 0 && p->settle_us != 0 && uptime_us() >= p->settle_us) settle_fire(slot, p);",
     "    if (p->settle_idx >= 0 && p->settle_us != 0 && uptime_us() >= p->settle_us + 1) settle_fire(slot, p);"),
    # ("the settle dodges a pull it misreads as the sharp one") went with the 2026-11-19 fix: the
    # settle now fires only after its quick look has landed (pull_idx -1), and a show() of any
    # card clears the settle, so no pull of `i` can be open when it fires — the guard stays as
    # a defence, and its mutant is equivalent.
    ("glance is a show wearing a different name",
     "    if (orb_photo_plane_request_quick(slot, &row, p->plane[p->back]) != ESP_OK) {",
     "    if (orb_photo_plane_request(slot, &row, p->plane[p->back]) != ESP_OK) {"),
    ("glance at the card already shown re-opens the window",
     "    if (up_is(p, i, &row) && p->img && !p->soft) {\n        // the photo is up",
     "    if (0 && up_is(p, i, &row) && p->img && !p->soft) {\n        // the photo is up"),
    ("a second glance re-posts the running peek",
     "    if (pull_is(p, i, &row) && p->quick && p->settle_idx == i) {",
     "    if (0 && pull_is(p, i, &row) && p->quick && p->settle_idx == i) {"),
    ("show() leaves the abandoned glance's settle armed",
     "    // gal6 §3: this ask replaces whatever quick look was settling \u2014 the app wants THIS card,\n"
     "    // in focus, and a sharp read behind an abandoned glance is a photo nobody asked to see\n"
     "    p->settle_idx = -1;",
     "    // gal6 §3: this ask replaces whatever quick look was settling \u2014 the app wants THIS card,\n"
     "    // in focus, and a sharp read behind an abandoned glance is a photo nobody asked to see"),
    ("a retiring pair leaves its window armed",
     "    p->settle_idx = -1;             // gal6 §3: glass gone, so the sharp read behind the peek\n"
     "    p->quick = false;               // is owed to nobody \u2014 a returning app asks again",
     "    p->quick = false;"),
    # ---- gal7 §1.3: the safety rule, each door and each pose with the mutant that names it ----
    # (the spec's demand: the safety mutants must move a witness, not a compiler)
    ("trans_finish removed from orb_photos_release (row 5's witnesses)",
     "    trans_finish(slot, p, 0);     // \u00a71.3: before the plane or the images, every time\n"
     "    img_destroy(p);\n    pair_retire(slot, p);         // in flight: orphaned, never freed under the worker",
     "    img_destroy(p);\n    pair_retire(slot, p);         // in flight: orphaned, never freed under the worker"),
    ("trans_finish removed from the FAIL branch (row 6)",
     "                 (long)p->pull_idx, p->name, p->key, why);\n        trans_finish(slot, p, 0);",
     "                 (long)p->pull_idx, p->name, p->key, why);"),
    ("the deadline check inverted (row 3 never finishes, row 1 never poses)",
     "        if (uptime_us() >= p->trans_until_us) trans_finish(slot, p, 1);   // the deadline\n"
     "        else trans_step(slot, p);",
     "        if (uptime_us() < p->trans_until_us) trans_finish(slot, p, 1);   // the deadline\n"
     "        else trans_step(slot, p);"),
    ("img2 not created, the src repointed anyway (row 1: no live pose, one image, no transition)",
     "    p->img2 = lv_image_create(orb_ui_screen(slot));\n    if (!p->img2)",
     "    p->img2 = NULL; lv_image_set_src(p->img, &p->dsc[p->front]);\n    if (!p->img2)"),
    ("trans_finish rolls backward (row 4b: forward is the promise)",
     "    if (promote && p->trans_until_us) img_present(slot, p);",
     "    if (promote && p->trans_until_us) { p->front ^= 1; p->back ^= 1; img_present(slot, p); }"),
    ("a glance does not finish a live promotion at its door (row 7b: img2 leaks, trans stale)",
     "    trans_finish(slot, p, 1);             // \u00a71.3, and ruling 24's glance is instant: a quick look never dissolves",
     "    // (mutant: glance does not finish the running promotion at its door)"),
    ("the glass-off door leaves the second image standing (row 5's dbl_del witness)",
     "    trans_finish(slot, p, 0);     // \u00a71.3: the second image goes with the first, no promote off glass",
     "    ;"),
    ("the swap front records on refusals too (RANGE would keep an intent)",
     "    if (r == ORB_PHOTOS_OK) {\n        photos_slot_t *p = slot_get(slot);\n"
     "        if (p) { p->trans_kind = kind; p->trans_ms = cms; }",
     "    {\n        photos_slot_t *p = slot_get(slot);\n"
     "        if (p) { p->trans_kind = kind; p->trans_ms = cms; }"),
    ("the kind gate moved after the gates (row 8/row 10's order)",
     "    if (kind < ORB_PHOTO_TRANS_NONE || kind > ORB_PHOTO_TRANS_ZOOM) return ORB_PHOTOS_RANGE;",
     "    if (kind == 77) return ORB_PHOTOS_RANGE;"),
    ("the ms clamp floor widened (row 9's 5 ms would run a 5 ms animation)",
     "        else if (cms > 0 && cms < ORB_PHOTO_TRANS_MS_MIN) cms = ORB_PHOTO_TRANS_MS_MIN;",
     "        else if (cms < 0) cms = 0;"),
    ("a slide poses the incoming image on the wrong side (row 2's x2 is the nudge, BLEND moves nothing)",
     "    else if (kind == ORB_PHOTO_TRANS_SLIDE_L)\n        lv_obj_align(p->img2, LV_ALIGN_CENTER, W, p->dy);",
     "    else if (kind == ORB_PHOTO_TRANS_SLIDE_L)\n        lv_obj_align(p->img2, LV_ALIGN_CENTER, -W, p->dy);"),
    ("the ZOOM pivot stayed at the corner: it grows from the top left",
     "        lv_image_set_pivot(p->img2, W / 2, W / 2);", "        ;"),
    ("the ZOOM draws the plane without its alpha: the black square shows",
     "        lv_image_set_src(p->img2, &p->dsca[p->front]);", "        ;"),
    ("the alpha is never written: the corners are whatever the heap held",
     "    if (p->plane[0]) { memset(p->plane[0], 0, ORB_PHOTOS_PLANE_B); fill_alpha(p->plane[0]); }",
     "    if (p->plane[0]) { memset(p->plane[0], 0, ORB_PHOTOS_PLANE_B); }"),
    ("the rim-only fill's band is too narrow for the flat rows",
     "        if (fabsf(dy) > c - (float)RIM - 2.0f) {           // the flat rim rows: every pixel",
     "        if (fabsf(dy) > c - 1.0f) {           // the flat rim rows: every pixel"),
    ("the rim-only fill's solid span reaches into the rim",
     "        const int il = xl + 2 * RIM + 1, ir = xr - 2 * RIM - 1;   // surely inside between these",
     "        const int il = xl + RIM - 1, ir = xr - RIM + 1;   // surely inside between these"),
    ("the alpha's rim is hard: no antialiasing",
     "    float v = c - sqrtf(dx * dx + dy * dy) + 0.5f;         // 1 inside, 0 a pixel out",
     "    float v = (c - sqrtf(dx * dx + dy * dy)) > 0.0f ? 1.0f : 0.0f;"),
    ("the ZOOM goes linear: no ease",
     "        const double e = 1.0 - (1.0 - t) * (1.0 - t) * (1.0 - t);", "        const double e = t;"),
    ("BLEND poses the incoming at cover: the cut wears a fade's clothes (row 1's opa2 0)",
     "    if (kind == ORB_PHOTO_TRANS_BLEND)\n        lv_obj_set_style_image_opa(p->img2, 0, LV_PART_MAIN);",
     "    if (kind == ORB_PHOTO_TRANS_BLEND)\n        lv_obj_set_style_image_opa(p->img2, LV_OPA_COVER, LV_PART_MAIN);"),
    ("the NO_GAL_TRANS escape hatch stops biting (row 12)",
     "        || getenv(\"NO_GAL_TRANS\") != NULL",
     "        || getenv(\"NO_GAL_TRANS_UNSET_SENTINEL\") != NULL"),
    ("the debug tail never rides (row 14: an unfinished transition is invisible)",
     "        if (p->trans_until_us) {                  // gal7 \u00a71.4: the animation, only when one is",
     "        if (0) {                  // gal7 \u00a71.4: the animation, only when one is"),
    # ---- gal7-2: the album faces' gates, mapping and the select's one courtesy ----
    ("select stops dropping the in-flight pull",
     "    if (p->pull_idx >= 0) orb_photo_plane_abandon(slot);   /* the pull is from the album left; a",
     "    if (0) orb_photo_plane_abandon(slot);   /* the pull is from the album left; a"),
    ("select drops a pull it never earned the right to drop",
     "    r = orb_photo_album_select(i);\n"
     "    if (r == ORB_PHOTO_ALB_NO_ALBUM) { r = ORB_PHOTOS_RANGE; goto out; }   /* bad i: none      */",
     "    if (p->pull_idx >= 0) orb_photo_plane_abandon(slot);\n"
     "    r = orb_photo_album_select(i);\n"
     "    if (r == ORB_PHOTO_ALB_NO_ALBUM) { r = ORB_PHOTOS_RANGE; goto out; }   /* bad i: none      */"),
    ("select's bad album leaks the engine's private sentinel",
     "    if (r == ORB_PHOTO_ALB_NO_ALBUM) { r = ORB_PHOTOS_RANGE; goto out; }   /* bad i: none      */",
     "    if (0) { r = ORB_PHOTOS_RANGE; goto out; }   /* bad i: none      */"),
    ("the album count asks the engine before it asks the card",
     "    if ((r = card_gate()) != ORB_PHOTOS_OK) goto out;\n    r = orb_photo_album_count();",
     "    r = orb_photo_album_count();\n    if ((r = card_gate()) != ORB_PHOTOS_OK) goto out;"),
    ("the name's small-buffer refusal stops wearing the RANGE face",
     "    else if (r == ORB_PHOTO_ALB_NO_ALBUM || r == ORB_PHOTO_ALB_SMALL)\n"
     "                                                    r = ORB_PHOTOS_RANGE;                       /* one RANGE each */",
     "    else if (r == ORB_PHOTO_ALB_NO_ALBUM)\n"
     "                                                    r = ORB_PHOTOS_RANGE;                       /* one RANGE each */"),
    # §71: the scope step refuses a slot outside the table on its own (the slot-slug seam is
    # NULL there, on the device as in the fake), so the slot gate alone is no longer a door a
    # mutant can open: this one takes both away, and a bad slot must still never reach the engine
    ("the album count forgets its slot gate and its scope step",
     "int32_t orb_photos_album_count(int slot) {\n    lock();\n    int32_t r;\n"
     "    if (slot < 0 || slot >= ORB_APP_CAP) { r = ORB_PHOTOS_DENIED; goto out; }\n"
     "    if ((r = scope(slot)) != ORB_PHOTOS_OK) goto out;",
     "int32_t orb_photos_album_count(int slot) {\n    lock();\n    int32_t r;\n"
     "    if (slot >= ORB_APP_CAP) { r = ORB_PHOTOS_DENIED; goto out; }"),
]


def main():
    src = open(SRC).read()
    hdr = open(HDR).read()
    mutemode = "--mutations" in sys.argv[1:]
    with tempfile.TemporaryDirectory() as d:
        exe = build(src, hdr, d)
        fails = checks(exe, quiet=False)
    surface_t = load_shipped()
    sfails = surface(surface_t, quiet=mutemode)
    if not mutemode:
        # the suite's name first, the http and gallery suites' shape: the line reads as one
        # suite's verdict rather than a bare number in a log
        print("photos: %d failed" % (fails + sfails))
    rc = 1 if (fails or sfails) else 0
    if mutemode:
        caught = 0
        for desc, old, new in MUTATIONS:
            if src.count(old) != 1:
                print("MISSED  %s (anchor found %d times — suite drift)" % (desc, src.count(old)))
                rc = 1
                continue
            with tempfile.TemporaryDirectory() as d:
                exe = build(src.replace(old, new), hdr, d) if src.replace(old, new) != src else None
                if exe is None:
                    print("MISSED  %s (no-op mutant)" % desc)
                    rc = 1
                    continue
                m = checks(exe, quiet=True)
                if m:
                    print("bit     %s" % desc)
                    caught += 1
                else:
                    print("MISSED  %s" % desc)
                    rc = 1
        # the surface pins' own mutants: string edits of the shipped texts they lint
        for desc, key, old, new in TEXT_MUTATIONS:
            text = surface_t[key]
            if text.count(old) != 1:
                print("MISSED  %s (anchor found %d times in %s — suite drift)"
                      % (desc, text.count(old), key))
                rc = 1
                continue
            t = dict(surface_t)
            t[key] = text.replace(old, new)
            if surface(t, quiet=True, run_binds=False):
                print("bit     %s" % desc)
                caught += 1
            else:
                print("MISSED  %s" % desc)
                rc = 1
        n = len(MUTATIONS) + len(TEXT_MUTATIONS)
        print("mutants caught %d/%d" % (caught, n))
    sys.exit(rc)


if __name__ == "__main__":
    main()
