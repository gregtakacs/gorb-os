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

/* The cache directory (design §4's ORB_GAL_CACHE) and the mount-time mkdirs, so the door
 * and the task create exactly what the formats say. */
const char *orb_photo_cache_dir(void);
void orb_photo_ensure_dirs(void);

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

/* Re-walk: G3 after add/delete-all. Queues; answers at once; a duplicate parked WAKE
 * collapses into the one already there. */
void orb_photo_invalidate(void);

/* The index's generation: moves when the index moves (G2's import, §4). */
uint32_t orb_photo_gen(void);

/* How many visible files the last walk of Photos/ found and could not name (ruling 20: an
 * accent, one of / \ : * ? " < > |, a trailing space or dot, more than 55 bytes). They get
 * no row; G3's page says how many there are and that a rename shows them. 0 before a walk. */
uint32_t orb_photo_unnamed(void);

/* A snapshot of the rows, in walk order, copied under the worker's mutex — a memcpy of
 * the served state, never a card read. Answers the row count whether or not `cap` held
 * them all, 0 before the first pass. */
int orb_photo_rows(orb_photo_row_t *out, int cap);

/* One row by name; false when no row with that name stands in the served index. */
bool orb_photo_row_by_name(const char *name, orb_photo_row_t *out);

/* "/sd/apps/gallery/cache/<key><ext>" for a serving caller: key must be the twelve hex
 * digits a row can carry, ext one of ".disc", ".th", ".jpg" — a caller that could spell
 * a suffix could spell any file, so it cannot. False writes nothing. */
bool orb_photo_cache_path(const char key[ORB_GAL_KEY_HEX + 1], const char *ext,
                          char *out, size_t outsz);

#ifdef __cplusplus
}
#endif
#endif
