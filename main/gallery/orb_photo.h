/* orb_photo.h — the gallery's conversion engine and its caches (gal1-design §4, §5, §7, §9).
 *
 * The worker's hot half: everything that knows tjpgd and esp_new_jpeg lives behind this
 * seam. main/net/ may not name either library (design §10.1, the suite's first lint); the
 * door in main/net/orb_net.c parses a query, calls the bench below, and sends what comes
 * back. A step-4 task will walk the index and call the engine directly.
 *
 * The engine converts one source into up to three cache targets under the key (§4): the
 * disc (48-byte header + cut rows), the (b) thumbnail (96×96 RGB565), and the (c) preview
 * (the width-rule JPEG). The writer owns its buffers and its piece order; the SD lock is
 * held per 32 KB piece and every yield comes after a release, so a press is answered
 * between pieces. A host fixture builds the .c verbatim under ORB_PHOTO_HOST_TEST.
 */
#ifndef ORB_PHOTO_H
#define ORB_PHOTO_H

#include <stdbool.h>
#include <stdint.h>

#include "esp_err.h"

#include "orb_photo_fmt.h"
#include "orb_photo_tree.h"   /* ORB_PHOTO_SLUG_MAX, the tree builder (§71) */

#ifdef __cplusplus
extern "C" {
#endif

/* The one sink typedef, Contract 4's byte-pump: the door feeds it httpd_resp_send. It is
 * answered with chunks no larger than 32 KB. Nonzero keeps the pump going; zero stops it. */
typedef int (*orb_photo_sink)(const void *p, size_t n, void *arg);

/* What to convert, and how. The first four fields are the Contract's: every caller, door
 * or task, names them. The knobs after them carry G0's door parameters through the bench;
 * zero on every one of them means the shipped default (quality 75, chunk 32 KB, auto
 * scale, plain reads, writes on, (c) gated by want_prev alone). */
typedef struct {
    const char *path;             /* the source, absolute where it is mounted from */
    uint32_t size;                /* its byte count; 0 = the engine stats it once */
    char key[ORB_GAL_KEY_HEX + 1];/* the target key; empty = derive it (basename + size) */
    bool want_prev;               /* the caller's "no <key>.jpg yet" answer */
    int quality;                  /* (c) at this q; 0 = the amendment's 75 */
    int scale;                    /* forced tjpgd scale 0..3, or -1/0 = the plan's pick */
    int chunk_kb;                 /* the reader's piece size, kB; 0 = 32 */
    int tile;                     /* 1 = lend the display tile for card reads (ruling 15) */
    int ws_int;                   /* 1 = tjpgd's pool internal: G0's ws=int comparison knob */
    int enc_int;                  /* 1 = the encoder keeps its internal choice: encmem=int */
    int write_cache;              /* 0 = decode and measure, write nothing (door's write=0) */
    int mirror;                   /* the source is held mirror-imaged: a front-camera take */
    orb_photo_sink sink;          /* the send=1/send=2 echo, below; NULL normally */
    void *sink_arg;               /* ... and its handle */
    int send;                     /* 1 = plane, 2 = (c), 0 = nothing echoed */
} orb_photo_src_t;

/* Where the (c) preview stands once the run is done — the nested prev object's open. */
typedef struct {
    int open;                     /* 1 = the cache holds a (c) the card may show */
    int w, h;                     /* its geometry as encoded, 0 until it is */
    const char *why;              /* short text: what stopped it, or "kept" */
} orb_photo_prev_t;

/* What the conversion did. err is a gal_reason_t code, 0 for success; rc is the raw
 * JDR_* code, kept for the bench's answer. Nothing is half-open: a failed write closes
 * its temp and leaves the old file standing (the rename story, design §4). */
typedef struct {
    int err;                      /* 0 = READY; else why not, §4's reason column */
    int rc;                       /* tjpgd's own verdict, the last one seen */
    const char *msg;              /* short text naming the refusal, for the door's body */
    int orient;                   /* the EXIF orientation the head said */
    int dec_orient;               /* composed EXIF x rot (x mirror): the band's map */
    int scale;                    /* the tjpgd scale actually used, 0..3 */
    int dec_w, dec_h;             /* the raw frame tjpgd reported, pre-orientation */
    int crop_x, crop_y, crop_w, crop_h;   /* the source-space rect actually converted */
    uint32_t src_bytes;           /* the stat the engine took when the caller's was 0 */
    char key[ORB_GAL_KEY_HEX + 1];/* what it derived, when the caller gave none */
    int out_w, out_h;             /* the destination square the band wrote */
    int disc_rows_written;        /* cut rows out on the disc; 0 = nothing written */
    uint32_t disc_bytes;          /* the .disc file once renamed into place */
    uint32_t peek_bytes;          /* gal6 §2: the .peek beside it, 0 when it was skipped */
    int th_w, th_h;               /* (b) as written; th_bytes 0 = it was skipped */
    uint32_t th_bytes;
    uint32_t jpg_bytes;           /* (c) as encoded and written, or kept on the card */
    int jpg_overflow;             /* (c) would not fit its 256 KB buffer: §9's retry signal */
    int enc_err;                  /* the encoder's own refusal, G0's prev.err verbatim */
    orb_photo_prev_t prev;        /* the (c) as it stands */
    int orig_q;                   /* the bench's retry: the quality that overflowed */
    uint32_t orig_jpg;            /* ... and the bytes it would have been */
    /* G0's meter, same units, same clock */
    int prep_ms, decode_ms, read_in_decode_ms, yield_ms, yields, enc_ms, enc_blocks;
    int write_ms, total_ms, read_kb_s, pieces, tiled;
    double box_ms, thumb_ms;
    bool wrote;
    unsigned internal_before, internal_after_open, largest_before, largest_after_open,
             internal_min;        /* the prev object's internal-RAM line */
} orb_photo_res_t;

/* The bench's own opts: the door's parsed query, nothing more (Contract 4). */
typedef struct {
    const char *path;             /* required, absolute */
    int scale;                    /* -1 = auto */
    int chunk_kb;                 /* 0 = 32 */
    int tile;
    int write;                    /* 0 = measure only */
    int send;                     /* 1 = plane echo, 2 = (c) echo */
    int prev;                     /* 0 = leave (c) alone entirely */
    int quality;                  /* 0 = 75 */
    int ws_int;
    int enc_int;
    orb_photo_sink sink;          /* the echo pump, for send */
    void *sink_arg;
} orb_photo_bench_opts_t;

/* Convert one source through the six steps of design §5, on the caller's task. The crop
 * parameter is the saved crop, or NULL for the auto centre square. Every allocation is
 * PSRAM; the tjpgd pool is 4 KB; the callback yields every ~20 ms at G0's budget. On any
 * nonzero res->err nothing was renamed into place. Returns ESP_OK when the target is READY. */
int orb_photo_convert(const orb_photo_src_t *src, const gal_crop_t *crop, orb_photo_res_t *res);

/* One whole conversion, timed, answered with G0's JSON object — every field the bench
 * answered, same units, plus prev.open's "why" text and the retry fields the amendment
 * asks for when (c) overflows at quality 75. Returns res.err. out is the caller's buffer;
 * the door sends it whole. */
int orb_photo_bench(const orb_photo_bench_opts_t *o, char *out, size_t outsz);

/* §71.2: the mkdirs of one photo app's tree — /sd/images, /sd/images/<slug> and its .cache
 * and .up — under the card lock. A slug orb_photo_tree_dir refuses makes nothing. Every card
 * path the engine and its routes build is under one app's tree (orb_photo_tree.h). */
void orb_photo_ensure_dirs(const char *slug);

/* ---- the owner (§71.5): the one app whose tree the engine indexes ------------------------
 * All task-safe (the ix lock). Nothing in the OS names a particular app: the owner is chosen
 * at boot as the first installed app holding the photos permission, and moves with a route
 * window (orb_photo_claim) or an app coming on the glass. */
#define ORB_PHOTO_CLAIM_WAIT_MS 2000

/* Make `slug`'s tree the engine's. The same owner: true, nothing happens. Otherwise the served
 * index is emptied at once (rows 0, albums the root only, selection 0, tallies 0), the
 * generation moves, a running conversion is told to stop, and the worker is sent the switch
 * and then a full pass: true. False, changing nothing: a slug orb_page_slug_ok refuses, no
 * worker, or a route holding the engine for ANOTHER slug — that ask is remembered (the latest
 * wins) and applied by orb_photo_unclaim. */
bool orb_photo_use(const char *slug);
bool orb_photo_owner_is(const char *slug);          /* false for NULL/"" or no owner */
bool orb_photo_owner(char out[ORB_PHOTO_SLUG_MAX]); /* the owner asked; false + out[0]=0 for none */
/* The app was uninstalled or lost the permission: when it is the owner the engine drops to NO
 * owner (the index emptied as above, the generation moved, a conversion stopped, no pass). Its
 * tree on the card is not touched (§71.6). Any other slug: nothing. */
void orb_photo_forget(const char *slug);
/* A route's window, httpd task only. ESP_OK: the engine's APPLIED tree is slug's and stays so
 * until orb_photo_unclaim; a use for another slug waits meanwhile. When slug is not the owner:
 * another photo app on the glass is ESP_ERR_INVALID_STATE and nothing changes; otherwise the
 * engine switches to slug and this waits (bounded, ORB_PHOTO_CLAIM_WAIT_MS, never holding a
 * lock) for the worker to apply it — ESP_ERR_TIMEOUT if it did not. ESP_ERR_INVALID_ARG: a bad
 * slug. ESP_ERR_NO_MEM: no worker. */
esp_err_t orb_photo_claim(const char *slug);
void orb_photo_unclaim(void);                       /* ends the window; applies a waiting use */

/* ---- the worker (design §3, §6): the task, its queue, the served index ----------------- */

/* The walk's batch: the readdir pass holds the card for this many entries and no more,
 * releasing between batches so a page read of the theme cache is never queued behind a
 * whole listing (design §3's amendment). */
#define ORB_GAL_WALK_BATCH 64
/* The full re-walk's period, even with nothing else moving (§3's wake (v)). */
#define ORB_GAL_RESCAN_S   600

/* The row struct the served index answers with — the shape G2's imports and G3's list
 * route read (design §6): the name, the size the key was built from, the 12-hex key and
 * the status triple, straight out of index.bin's record. */
typedef gal_row_t orb_photo_row_t;

/* Start the worker: the task, its queue, the source registration — and nothing else. It
 * reads no card, so a board with no card pays no boot time; the first pass waits for the
 * mount like every other. Refused at creation (no memory) with an error logged; the API
 * below then answers ESP_ERR_NO_MEM and a later orb_photo_start() may still succeed. */
esp_err_t orb_photo_start(void);

/* Re-render one original by name: G3's crop save, G2's convert-on-demand, the door. The
 * name is validated here, the row goes PENDING with fails cleared (created from one stat,
 * ENOENT refused), and the queue carries the rest: the call never blocks. */
esp_err_t orb_photo_request(const char *name);

/* gal8 (owner 2026-11-20: "yeah I got them, they're just not ready yet"): an upload's original
 * just landed at `name` (a display path) with `size` bytes — list it now, PENDING, under its
 * album, so the page shows it from this moment rather than from the pass that finds it. Index
 * only: no card touch, no job (the crop part's orb_photo_request() queues the conversion, and
 * the walk's merge adopts the row as it stands). A row already standing is left alone; a full
 * index, or no worker, answers false and the walk lists the file later. */
bool orb_photo_note_added(const char *name, uint32_t size);

/* The last walk's folder tallies: folders it could not use (a bad name) and folders past the
 * table's 16th. 0 and 0 before the first walk. Read by the gallery's state route. */
void orb_photo_walk_tallies(uint32_t *folders_bad, uint32_t *folders_more);

/* Re-walk: G3 after add/delete-all. Queues; answers at once; a duplicate parked WAKE
 * collapses into the one already there. */
void orb_photo_invalidate(void);

/* The index's generation: moves when the index moves (G2's import, §4). */
uint32_t orb_photo_gen(void);

/* How many visible files the last walk of Photos/ found and could not name (ruling 20: an
 * accent, one of / \ : * ? " < > |, a trailing space or dot, more than 55 bytes). They get
 * no row; G3's page says how many there are and that a rename shows them. 0 before a walk. */
uint32_t orb_photo_unnamed(void);

/* ---- albums (gal7-2 §2.3, ruling 25): the engine half of the app's four imports -------
 * The selection is one int8 under the index lock, the served generation is its sum with the
 * index's own, and the filter rides inside gal_ready_nth so every existing numbering rule
 * keeps meaning. These four answer the engine's own sentinels (ORB_PHOTO_ALB_* in
 * orb_photos.c's include of this header): NO_ENGINE when the worker is not stood up,
 * NO_ALBUM for an i the table does not hold, SMALL when a name will not fit the caller's
 * cap; album_name answers the name's byte count (0 for the root album, whose name is the
 * empty string the app spells Gallery), album_photos a READY count, album_select 0. A
 * select of the album already selected answers 0 and moves nothing, gen included. */
#define ORB_PHOTO_ALB_NO_ENGINE (-1000)
#define ORB_PHOTO_ALB_NO_ALBUM  (-1001)
#define ORB_PHOTO_ALB_SMALL     (-1002)
int32_t orb_photo_album_count(void);
int32_t orb_photo_album_name(int32_t i, char *buf, int32_t cap);
int32_t orb_photo_album_photos(int32_t i);
int32_t orb_photo_album_select(int32_t i);

/* A snapshot of the rows, in walk order, copied under the worker's mutex — a memcpy of
 * the served state, never a card read. Answers the row count whether or not `cap` held
 * them all, 0 before the first pass. */
int orb_photo_rows(orb_photo_row_t *out, int cap);

/* One row by name; false when no row with that name stands in the served index. */
bool orb_photo_row_by_name(const char *name, orb_photo_row_t *out);

/* The card's own spelling of a photo's name, for a route that names an EXISTING photo. FAT
 * looks a name up without regard to case, so `IMG_1.JPG` opens the file the walk recorded as
 * `img_1.jpg` — and every key, cache path, crops row and hush computed from the bytes a route
 * was handed would then name a photo the card does not hold. Under the index mutex, never the
 * card, never a wait: when one row's name equals `name` ignoring ASCII case (bytes A-Z/a-z
 * fold; every other byte, UTF-8 sequences included, compares exactly), that row's name goes
 * into `out` and the answer is true; otherwise `name` is copied unchanged and the answer is
 * false. An exact match wins over a folded one — the card can hold no two names differing only
 * in case, but this does not lean on it. False, with the name as given, is also the answer
 * before the first pass and with no worker: a photo USB filed and not yet walked keeps the
 * spelling its caller spoke, and an 8.3 alias (`IMG_12~1.JPG`) has no row at all. */
bool orb_photo_canon_name(const char *name, char out[ORB_GAL_NAME_MAX]);

/* "/sd/images/<slug>/.cache/<key><ext>": slug is the app whose tree it is (a route's own
 * slug, or the engine's applied owner), key the twelve hex digits a row can carry, ext one of
 * ".disc", ".th", ".jpg", ".crop.jpg", ".peek" — a caller that could spell a suffix or a folder
 * could spell any file, so it cannot. A bad slug, key or ext is false and writes nothing. */
bool orb_photo_cache_path(const char *slug, const char key[ORB_GAL_KEY_HEX + 1],
                          const char *ext, char *out, size_t outsz);

/* ---- the planes and the READY rows (gal2 §4): the worker's second job kind ----------- */

/* A slot's plane state. FREE is an empty entry and the answer a caller gets after it
 * adopted or dropped one result; BUSY means a read is queued or running; ABANDON is the
 * caller's own mark — the plane is its again once poll answers FREE; OK and FAIL are the
 * read's answers, and poll answers each of them exactly once. */
#define ORB_PHOTO_PLANE_FREE     0
#define ORB_PHOTO_PLANE_BUSY     1
#define ORB_PHOTO_PLANE_ABANDON  2
#define ORB_PHOTO_PLANE_OK       3
#define ORB_PHOTO_PLANE_FAIL     4

/* The why behind a FAIL: NOCARD is the worker refusing a card it may not touch (ruling
 * 16 — unmounted or the MSC window), READ is any refusal along the file itself (gone,
 * truncated, padded, a header that cannot be parsed, an I/O error mid-payload), STALE is
 * the header naming another original — which also moved that row back to PENDING, so the
 * next gen reads higher and the photo comes back healed.
 *
 * gal6 §3, for a quick ask: a .peek that is gone, bounded wrong or unsigned is not a FAIL at
 * all — the job turns into the sharp read of the same row and answers with that file's result.
 * So READ behind a glance means the plate refused too, and STALE behind a glance means this
 * row's .peek header names another original (the plate's own header said so first, or it would
 * have been healed by now). Either way the flip ran once: one PENDING row, one re-render, and
 * that conversion writes the .disc and the .peek together. */
#define GAL_PLANE_NOCARD         1
#define GAL_PLANE_READ           2
#define GAL_PLANE_STALE          3

/* Queue <key>.disc into the caller's PSRAM plane — a 466x466 RGB565 square the caller
 * keeps valid until poll answers FREE or OK, and frees nothing before then. The row's
 * key/name/size are snapshotted here; app_slot is the wasm slot, 0..ORB_APP_CAP-1. The
 * call never blocks: a BUSY entry re-arms in place (one request per slot, newest wins),
 * and a job the queue could not take puts the entry back to FREE at once — the call still
 * answers ESP_OK, and the caller's next ask is the retry. ESP_ERR_INVALID_ARG on a bad
 * slot, a bad row or a NULL plane; ESP_ERR_NO_MEM before orb_photo_start(), like its
 * siblings. */
esp_err_t orb_photo_plane_request(int app_slot, const orb_photo_row_t *row, void *plane);

/* The same ask for a quick look (gal6 §3): <key>.peek, read, expanded at 233, pixel-doubled
 * into the panel's square and cut — the caller's plane holds a whole 466 plate either way, and
 * the release/poll contract does not change. A peek that is absent, the wrong size, unsigned or
 * signed by another photo makes THIS job a sharp read of the same row instead, so a photo
 * without a quick look still arrives; only the plate refusing too is a FAIL, with the same
 * three whys. */
esp_err_t orb_photo_plane_request_quick(int app_slot, const orb_photo_row_t *row, void *plane);

/* Write the quick look that a READY row's plate already implies (gal6 §6): the .disc's payload
 * read whole, expanded, boxed to 233, cut, and written under its own header by the temp-and-
 * rename path, so the file lands complete or not at all. No re-decode, and the row's status,
 * size and gen are not touched. Answers 1 when the .peek is on the card, 0 when nothing was
 * written — a wrong-sized, unsigned, foreign or half file is rewritten, a whole one is left
 * alone, and no memory, a pulled card or a closed write window answers 0 and tries again. */
int orb_photo_peek_heal(const char *key, uint32_t size);

/* gal8 (owner, 2026-11-20): the thumbnail sheet, cache/thumbs.bin (orb_photo_fmt.h's records).
 * heal: a READY photo's .th encoded and appended unless the sheet holds its key already; 1 when
 * written. compact: the sheet rewritten with only the records live() keeps, when the dead are
 * the larger part of a file worth it; 1 when rewritten. The worker's pass calls both. */
int orb_photo_sheet_heal(const char *key);
int orb_photo_sheet_compact(bool (*live)(const char *key));
/* A re-conversion's new crop is a new thumbnail under the same key: forget the key's record, and
 * the next heal appends the new one (the last record for a key wins). */
void orb_photo_sheet_forget(const char *key);

/* The caller's task polls: the state now, *why the fail reason on FAIL and 0 otherwise.
 * OK and FAIL are one-shot: answering one flips the entry to FREE, so a result is adopted
 * or dropped exactly once. */
uint8_t orb_photo_plane_poll(int app_slot, int *why);

/* The worker's state for /status?full=1 (firmware only): JSON members, no braces. */
int orb_photo_debug(char *b, size_t n);

/* Abandon the read: nothing more is written to the plane and poll answers FREE at the
 * piece boundary — the worker re-reads the entry between pieces, so the release handshake
 * is one piece long, never more. A FREE entry is a no-op, and the caller owns its plane
 * again either way. */
void orb_photo_plane_abandon(int app_slot);

/* The READY rows in the served index, answered under the index mutex — never the card,
 * never a wait. 0 before the first pass and while no worker stands; a count of READY rows
 * is a state, not a card error. */
int orb_photo_ready_count(void);

/* The i-th READY row in index (walk) order — the same numbering orb_photo_ready_count()
 * counts. False outside it, out untouched. */
bool orb_photo_ready_row(int32_t i, orb_photo_row_t *out);

/* Ruling 28, revised by the owner on 2026-11-20 (gal8-1): the page goes first and the gallery
 * keeps running. The signal is "the page is using the card NOW", not "a page was opened
 * lately": every card piece the page server reads or writes — one streamed chunk of a gallery
 * file route, one upload body chunk, one piece of an app page — renews a short LEASE, and the
 * lease lapses ORB_PHOTO_PAGE_LEASE_MS after the last renewal. The gallery's worker then waits
 * out a live lease between its own card pieces (steps of 20 ms, one wait capped at 2 s), and a
 * piece already in progress finishes whole: the page waits at most one 32 KB piece (ruling 15)
 * and a photo is only ever later, never refused — the viewer posts its reads whatever the page
 * is doing. The settings page document is served from flash and takes no lease. Both worlds
 * compile the lease: on the host the fixture owns its clock and its wait step. */
#define ORB_PHOTO_PAGE_LEASE_MS 400u
void orb_photo_page_card(void);            /* one card piece of the page: renew the lease */
bool orb_photo_page_live(void);            /* the lease is live: the worker owes the page a turn */

/* What the yielding cost since boot: the readout's yield_ms and yields_page. Either half may
 * be NULL. The worker's own arm writes them; every page request reads them off /status?full=1. */
void orb_photo_page_stat(uint32_t *yield_ms, uint32_t *yields);

/* ---- the worker's seams for the routes (gal3 design §4): crops.json, and holding the
 * worker off a photo. These four are what G3's handlers call; there is no HTTP here. */

/* crops.json: save (crop != NULL, gal_crop_ok) or clear (NULL: back to auto) one photo's row.
 * Under the crops lock (taken within wait_ms, else ESP_ERR_TIMEOUT): read cache/crops.json in
 * pieces (absent = empty; refused = empty, logged once), gal_crops_put, gal_crops_emit into PSRAM,
 * write up/crops.json.tmp in ≤ 32 KB pieces, then unlink + rename into cache/ in one hold.
 * ESP_ERR_INVALID_ARG bad name or crop; ESP_ERR_INVALID_SIZE the table is full (a new name past
 * 2048 rows); ESP_ERR_INVALID_STATE no card or the USB window; ESP_ERR_NO_MEM no PSRAM; ESP_FAIL
 * the card refused. Clearing a name with no row is ESP_OK and writes nothing. Queues nothing: the
 * caller calls orb_photo_request(). */
esp_err_t orb_photo_crop_save(const char *name, const gal_crop_t *crop, uint32_t wait_ms);

/* the crops table for a reader (the list route): the same load the worker does, under the crops
 * lock (wait_ms). Answers the row count with *out a PSRAM array the caller heap_caps_free()s
 * (NULL when 0), or -1 (no card, USB window, no PSRAM, lock not had) with *out NULL. */
int orb_photo_crops_load(gal_crop_ent_t **out, uint32_t wait_ms);

/* Hold the worker off one photo (name) or every photo (NULL), and wait up to wait_ms until it has
 * let go: for a name, until no conversion of that name is running; for NULL, until no pass is
 * running at all. While held the worker starts no pass (NULL) or skips that name (name), and a
 * conversion of a held name stops at its next 32 KB piece as a card read error (READ: retried,
 * never counted as the file's fault). ESP_OK when let go; ESP_ERR_TIMEOUT (the hold stays) when
 * not; ESP_ERR_INVALID_ARG for a name gal_photo_name_ok refuses. The hold lapses by itself
 * ORB_GAL_HUSH_MS (15000) after the last quiesce, so a caller that never resumes cannot stop the
 * worker for good. A second quiesce replaces the first. */
#define ORB_GAL_HUSH_MS 15000
esp_err_t orb_photo_quiesce(const char *name, uint32_t wait_ms);
void      orb_photo_resume(void);

/* ---- gal8-3: the album routes' engine half --------------------------------------------- */

/* The gallery's free-space floor (GAL_FREE_MIN beside the pass's reserve): a route that adds
 * bytes to the card leaves at least this much behind. */
#define ORB_GAL_FREE_MIN (8ull * 1024 * 1024)

/* The served index after a route moved files on the card: index.bin reloaded, edited with
 * gal_index_edit's op (GAL_EDIT_* in orb_photo_fmt.h; a and b are album names for the album ops,
 * display paths for MOVE/COPY/COPY_BARE), the selection carried, the generation moved, and the
 * file saved through the worker's own writer. The caller holds every pass off first. ESP_OK
 * saved; ESP_ERR_NO_MEM no worker or PSRAM; ESP_ERR_INVALID_ARG / _NOT_FOUND / _INVALID_STATE
 * (exists) / _INVALID_SIZE (full or too long) the edit refused, nothing changed; ESP_FAIL the
 * edit stands in memory and the save did not land (the next pass re-walks, re-converting at
 * worst — never a row pointing at another photo's cache). */
esp_err_t orb_photo_index_edit(int op, const char *a, const char *b);

/* crops.json's rows carried by the same ops: GAL_EDIT_MOVE / _COPY (display paths), or
 * GAL_EDIT_ALBUM_RENAME (album names: every `from/...` row goes under `to`). The crops writer's
 * own lock, funnel and declared write; a carry that matched no row writes nothing and answers
 * ESP_OK. Errors as orb_photo_crop_save's. */
esp_err_t orb_photo_crops_carry(int op, const char *from, const char *to, uint32_t wait_ms);

#ifdef __cplusplus
}
#endif
#endif
