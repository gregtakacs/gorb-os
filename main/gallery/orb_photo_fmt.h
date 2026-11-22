/* orb_photo_fmt.h — the gallery's formats and decisions, with no card (gal1-design §4, §5).
 *
 * The pure half of the gallery worker, the pattern of main/net/orb_geo.c: no IDF include, so
 * tools/host_photo_test.py compiles this .c as it stands and pins every number the card carries
 * and every choice the conversion takes that can be taken without one — the key, the EXIF and
 * marker sniff, the failure classification, the crop geometry and scale choice, the preview
 * geometry, the (b) header, the index.bin codec, the crops.json finder, the band accumulator
 * with its orientation map and its in-place disc cut, and the walk/index merge. The device half
 * (orb_photo.c, gal1-3/-4) calls these and decides nothing of its own. */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* §4: the key is 12 lowercase hex; the walk's cap is the owner's Q1 pick. */
#define ORB_GAL_KEY_HEX   12
#define ORB_GAL_MAX_FILES 2048
/* §4: the record is 80 bytes and the name field is FATFS's, one name sans directory. */
#define ORB_GAL_NAME_MAX  56
#define ORB_GAL_REC_BYTES 80
#define ORB_GAL_HDR_BYTES 48
/* gal7-2 §2: index.bin format 2 — the album in record byte 76, an album name
 * table behind the records. The record itself does not move. */
#define ORB_GAL_FMT_VERSION       2u
#define ORB_GAL_ALBUM_MAX         16u  /* table slots; slot 0 is always the root album */
#define ORB_GAL_ALBUM_NAME_LEN    55   /* byte 56 is the NUL: names run 1..55 */
#define ORB_GAL_ALBUM_TABLE_BYTES ((uint32_t)ORB_GAL_ALBUM_MAX * ORB_GAL_NAME_MAX)
/* §4 / orb_disc.h: a 466 px disc is 171,868 pixels = 343,736 payload bytes. */
#define ORB_GAL_SIDE      466
#define ORB_GAL_PAYLOAD   343736u
/* gal6 §2: the quick look is the same plate at half scale — a 233 px disc of 42,977
 * pixels = 85,954 payload bytes, in a .peek file of 48 + 85,954 = 86,002. Its side is
 * 233 because the rule is the panel's own, halved: ORB_GAL_SIDE / 2 + ORB_GAL_SIDE % 2.
 * The odd side is not a rounding choice: a 232 px square has no centre row for the
 * spans to be symmetric about, and it cannot be pixel-doubled into the panel's 466. */
#define GAL_PEEK_SIDE     233
#define GAL_PEEK_PAYLOAD  85954u
#define GAL_PEEK_SQUARE   (GAL_PEEK_SIDE * GAL_PEEK_SIDE)
/* §5.5: the (c) preview's cap and the encoder's width rule (odd widths moved internal RAM). */
#define ORB_GAL_PREV_MAX  1024
/* §2.2/§5.4: the band holds this many dest rows of sums; the engine's flush order needs it. */
#define ORB_GAL_BAND_ROWS 24

typedef enum {                                  /* index.bin's status column */
    GAL_PENDING = 0,
    GAL_READY = 1,
    GAL_UNSUP = 2,
    GAL_FAILED = 3,
    GAL_PARKED = 4
} gal_status_t;

typedef enum {                                  /* why a row is not READY (design §4) */
    GAL_R_NONE = 0,
    GAL_R_NOT_JPEG = 1,        /* no SOI where a JPEG should start, or PNG/HEIC/GIF */
    GAL_R_PROGRESSIVE = 2,
    GAL_R_UNSUPPORTED_JPEG = 3,/* the other JDR_FMT2/FMT3 cases: "can't read here" */
    GAL_R_TOO_SMALL = 4,       /* below 466 at the smallest decodable scale */
    GAL_R_READ = 5,            /* card error */
    GAL_R_TRUNC = 6,           /* JDR_INP/JDR_FMT1: the file ended wrong */
    GAL_R_WRITE = 7
} gal_reason_t;

/* gal_jpeg_markers' flags (design §5.2): what the segment walk saw before SOS. */
#define GAL_M_BASELINE    1u
#define GAL_M_PROGRESSIVE 2u
#define GAL_M_UNSUPPORTED 4u
#define GAL_M_SOS         8u

/* One crop, §2.5's numbers. `auto_crop` mirrors (b)'s flag bit0: the centre square. */
typedef struct {
    float    cx, cy, zoom;     /* centre on the EXIF-rotated original; zoom 1 = short side */
    int      rot;              /* the editor's extra quarter-turns, reduced mod 4 */
    uint32_t size;             /* the identity check against the original's size */
    bool     auto_crop;
} gal_crop_t;

/* A rect in source (unrotated) pixels at 1/1. */
typedef struct {
    int32_t x, y, w, h;
} gal_rect_t;

/* (b)'s header fields, design §4's table; the floats round-trip bit for bit. */
typedef struct {
    uint8_t    scale;          /* the tjpgd scale used, 0..3 (diagnostics; the door re-reads) */
    uint16_t   side;           /* 466 */
    uint32_t   payload;        /* 343736 */
    uint32_t   size;           /* the original's size: §2.1's identity */
    uint32_t   sw, sh;         /* source width/height at 1/1, EXIF-rotated */
    gal_crop_t crop;
    int8_t     orient;         /* the EXIF orientation used, 1..8 */
    uint8_t    flags;          /* bit0 = auto */
} gal_hdr_fields;

/* One index.bin record (§4) and the index itself. The row array is the caller's: the worker
 * owns PSRAM for it, sized by `cap` (<= ORB_GAL_MAX_FILES). gal7-2: byte 76 is the album id,
 * the index's album table's slot; 77..79 stay reserved-zero. */
typedef struct {
    char     name[ORB_GAL_NAME_MAX];
    uint32_t size;
    char     key[ORB_GAL_KEY_HEX + 1];
    uint8_t  status, reason, fails;
    uint8_t  album;
} gal_row_t;
_Static_assert(sizeof(gal_row_t) == ORB_GAL_REC_BYTES, "index.bin record must stay 80 bytes");

/* One album's name (gal7-2 §2): the folder name under Photos/ verbatim, or "" for the root
 * album every loose file belongs to — the app spells that one Gallery. Slot 0 is the root and
 * the table holds no second empty name; names 1.. all pass gal_photo_name_ok (ruling 25 reuses
 * ruling 20's rule rather than inventing a second one), unique and in strcmp order. */
typedef struct {
    char name[ORB_GAL_NAME_MAX];
} gal_album_t;

typedef struct {
    uint32_t   generation;                     /* bumps with every change (G2's seed) */
    uint32_t   walk_cap;                       /* the cap in force when this was written */
    uint32_t   count;
    gal_row_t *rows;                           /* capacity `cap` */
    uint32_t   cap;
    uint32_t   format;                         /* what the cache carried (0 = none); save writes
                                                  ORB_GAL_FMT_VERSION whatever this says */
    gal_album_t *albums;                       /* the caller's table, capacity ORB_GAL_ALBUM_MAX;
                                                  slot 0 is the root album, names 1.. sorted */
    uint32_t   album_n;                        /* filled slots, 1..ORB_GAL_ALBUM_MAX */
} gal_index_t;

/* One name the walk listed: what the readdir pass says about a current file (§4's merge input).
 * gal7-2: `album` is the index into the walk's own album table that owns this file — 0 for the
 * root's loose files. */
typedef struct {
    char     name[ORB_GAL_NAME_MAX];
    uint32_t size;
    char     key[ORB_GAL_KEY_HEX + 1];
    uint8_t  album;
} gal_walk_entry_t;

/* The walk's listing, in walk (directory) order. The entries are the caller's array; the merge
 * reads it and never grows it. gal7-2: the walk also hands over the album table its folders
 * produced (`albums`/`album_n`, same rule as gal_index_t's); the merge adopts it and stamps
 * album onto every row it takes from the walk. */
typedef struct {
    uint32_t          count;
    uint32_t          cap;
    gal_walk_entry_t *items;
    gal_album_t      *albums;
    uint32_t          album_n;
} gal_walk_t;

/* The merge's output: the keys no live row names, plus what the merge moved. */
typedef struct {
    uint32_t count;
    char   (*keys)[ORB_GAL_KEY_HEX + 1];       /* capacity `cap` */
    uint32_t cap;
    uint32_t requeue;                          /* rows the merge queued to re-render: a collision's
                                                  survivor (design §4's tie-break) */
} gal_prune_t;

/* The band of row sums (plan §2.2 step 4, the bench's acc): ORB_GAL_BAND_ROWS dest rows of
 * [sum r, sum g, sum b, count] per column. `plane` is the caller's zeroed RGB565 square. */
typedef struct {
    uint16_t (*acc)[4];                        /* [ORB_GAL_BAND_ROWS * ORB_GAL_SIDE] */
    uint16_t *plane;                           /* ORB_GAL_SIDE * ORB_GAL_SIDE */
    int      sx0, sy0, side;                   /* the crop at the decode's scale, §5.3 */
    int      orient, rot;                      /* the two halves of the pixel map */
    int      next_row;                         /* the first dest row not yet flushed */
} gal_band;

/* The (c) preview's geometry (§5.5): what the encoder opens at and what one strip costs. */
typedef struct {
    int32_t  width, height;                    /* width a multiple of 16, long side <= 1024 */
    int32_t  strip_bytes;                      /* width * 16 * 3 */
} gal_prev_t;

/* ---- the key (design §4) -------------------------------------------------------------- */

/* The photo name rule (ruling 20): 1..55 bytes of printable ASCII, no leading '.', none of
 * / \ : * ? " < > |, no trailing ' ' or '.'. Every name a row, a walk entry, request() or the
 * index holds passed it. Wider than orb_sd_name_ok, which still judges cache keys. */
bool gal_photo_name_ok(const char *name);

/* gal8-3: a photo's display path — the bare name for a root photo, `<album>/<name>` for a
 * folder's, each half passing the name rule and the whole at most 55 bytes. Rows, crops rows
 * and the key all carry it (gal7-design §11.3). */
bool gal_photo_path_ok(const char *path);
/* the display path of `name` in `album` ("" = the root) into out; false (out "") when it is not one */
bool gal_photo_path(const char *album, const char *name, char out[ORB_GAL_NAME_MAX]);
/* gal8: `leaf` fitted to stand in `album` — unchanged when it fits and n is 1; else its stem cut
 * (extension kept, " (n)" before it for n > 1) so the display path is 55 bytes; false, out "",
 * when it cannot be */
bool gal_fit_leaf(const char *album, const char *leaf, int n, char out[ORB_GAL_NAME_MAX]);

/* gal8 (owner, 2026-11-20): the thumbnail sheet, cache/thumbs.bin — every photo's thumbnail as
 * a small JPEG in one file, so the phone's page loads them all in one request instead of one
 * file open and one request each. Append-only records: 16 header bytes ("TH", the photo's key
 * as 12 lowercase hex, the JPEG's length as a little-endian u16), then the JPEG. A key may
 * appear more than once (a new crop re-heals it): the last record for a key is its thumbnail. */
#define ORB_GAL_SHEET_HDR      16
#define ORB_GAL_SHEET_REC_MAX  8192     /* one 96 px thumbnail's JPEG, with room to spare */
void gal_sheet_rec_pack(uint8_t hdr[ORB_GAL_SHEET_HDR], const char key[ORB_GAL_KEY_HEX + 1],
                        uint16_t len);
/* true with key and len for a well-formed header: the magic, 12 lowercase hex, 1..REC_MAX */
bool gal_sheet_rec_parse(const uint8_t hdr[ORB_GAL_SHEET_HDR], char key[ORB_GAL_KEY_HEX + 1],
                         uint16_t *len);

/* 12 lowercase hex of the low 48 bits of FNV-1a 64 over name, a NUL, then size in decimal. */
void gal_key(const char *name, uint32_t size, char key[ORB_GAL_KEY_HEX + 1]);

/* The FNV-1a 64 the key derives from, fold-continuable; the suite pins its vectors. */
uint64_t gal_fnv1a64(const void *data, size_t len, uint64_t hash);

/* ---- the sniff (design §5.1-2) -------------------------------------------------------- */

/* EXIF orientation (tag 0x0112 in IFD0): 1 when absent, unreadable or out of range. */
int gal_exif_orient(const uint8_t *p, size_t n);

/* Which SOF markers appear before SOS; the answer covers what the walk reached. */
int gal_jpeg_markers(const uint8_t *p, size_t n, unsigned *flags);

/* Why a file is not a photo, from tjpgd's JDR_* code and the first piece (design §5.2). */
gal_reason_t gal_classify(int jd_rc, const uint8_t *head, size_t n);

/* ---- the geometry (design §5.3, §5.5) ------------------------------------------------- */

/* The crop's source rect at 1/1 in the stored (unrotated) pixels, slid fully inside the
 * w x h frame. The crop's fractions are read on the photo as the editor shows it: `orient`
 * (EXIF 1..8, anything else reads as 1) and then c->rot quarter-turns clockwise, so both
 * are undone to find the centre in stored pixels (plan §2.5). */
bool gal_crop_rect(const gal_crop_t *c, int orient, uint32_t w, uint32_t h, gal_rect_t *out);

/* The largest tjpgd scale 0..3 whose rect still spans >= 466 on both axes, -1 for TOO_SMALL. */
int gal_scale_for(uint32_t rw, uint32_t rh);

/* (c)'s target geometry for a decoded frame: false when (c) cannot be encoded at all. */
bool gal_preview_geom(uint32_t fw, uint32_t fh, gal_prev_t *out);

/* Box-average `rows` RGB888 rows of a `sw`-wide frame into a `dw` x `dh` target block. */
void gal_prev_strip_fit(const uint8_t *src, int sw, int rows, uint8_t *dst, int dw, int dh);

/* ---- the (b) header (design §4) ------------------------------------------------------- */

/* The 48-byte header, crc included; the parse refuses anything it cannot vouch for.
 * A .disc header says 466 and 343,736 at 6..12, a .peek's says 233 and 85,954, and each
 * parse refuses the other's file on those bytes — with the crc valid, so the size fields
 * are the only thing telling a quick look from the plate. */
void gal_disc_hdr_pack(uint8_t h[ORB_GAL_HDR_BYTES], const gal_hdr_fields *f);
bool gal_disc_hdr_parse(const uint8_t h[ORB_GAL_HDR_BYTES], gal_hdr_fields *f);

/* True when these bytes cannot be this file's render: the size or the crop bits moved. */
bool gal_disc_stale(const uint8_t h[ORB_GAL_HDR_BYTES], uint32_t size, const gal_crop_t *crop);

/* ---- the quick look (gal6 §2) --------------------------------------------------------- */

/* Box-average the 466 plane's 2x2 boxes into the 233 SQUARE, in RGB565 channel-wise like
 * gal_prev_strip_fit does in RGB888, rounded by +2 >> 2. `plane` is a whole 466 x 466
 * square — call it before the disc cut, which destroys it. False and nothing written when
 * `out_cap_px` is under GAL_PEEK_SQUARE. */
bool gal_peek_box_down(const uint16_t *plane, uint16_t *out, uint32_t out_cap_px);

/* The 233 square into its disc, in place and forward, the way gal_disc_cut does for the
 * panel; returns the payload's byte count, 0 for a NULL plane or a short cut. */
size_t gal_peek_cut(uint16_t *sq);

/* The 233 square at the head of `sq` into the panel's 466 square where it lies, every peek
 * pixel filling its 2x2 box; rows bottom-up so nothing unread is overwritten. A quick read
 * expands its disc first and doubles here: the strided square that lands is the glass's own
 * layout, so the viewer's descriptor needs no second thought about which file filled the plane. */
void gal_peek_double(uint16_t *sq, uint32_t small);

/* The .peek's own 48 bytes: f->side and f->payload are the peek's, whatever the caller set. */
void gal_peek_hdr_pack(uint8_t h[ORB_GAL_HDR_BYTES], const gal_hdr_fields *f);
bool gal_peek_hdr_parse(const uint8_t h[ORB_GAL_HDR_BYTES], gal_hdr_fields *f);

/* gal2 §4 item 3's rule at the peek's size: a .peek is the header plus its payload and
 * nothing else — 86,002 bytes exact, refused at any other size. */
bool gal_peek_fits(uint64_t size);

/* ---- index.bin (design §4, format 2: gal7 design §2) ------------------------------------ */

/* The whole file's byte count — records plus the album name table — or 0 when the index does
 * not fit its own cap or its album table is unusable. */
size_t gal_index_size(const gal_index_t *ix);

/* The whole file into buf, refusing to write past `cap`; answers the bytes written or 0.
 * A refusal also covers rows the card's validators would refuse and an album table that
 * breaks its rule (see gal_index_unpack's list); nothing is written when it answers 0. */
size_t gal_index_pack(const gal_index_t *ix, uint8_t *buf, size_t cap);

/* Untrusted input: every bound refused, and the caller's struct untouched on a refusal. */
bool gal_index_unpack(const uint8_t *buf, size_t len, gal_index_t *ix, uint32_t cap);

/* The migration's v1 reader: the format-1 bounds exactly as the pre-album codec held them,
 * every row landing on album 0 with the root alone in the table. For the load path's
 * upgrade branch and nothing else; a refusal leaves the struct untouched as ever. */
bool gal_index_unpack_v1(const uint8_t *buf, size_t len, gal_index_t *ix, uint32_t cap);

/* The version probe for the migration branch (gal7 §2): the format byte of a plausible
 * index.bin — 1/2 for the matching version, 0 for "no cache" or any blob that is not ours. */
int gal_index_fmt_of(const uint8_t *buf, size_t len);

/* ---- crops.json (plan §2.5, format 2: gal3 design §3) ----------------------------------- */

/* Format 2 keys each row by a `name` member instead of by the JSON key, because orb_json cuts a
 * key at 31 bytes and a photo name runs to 55: a Pixel's
 * PXL_20261117_142233123.PORTRAIT.jpg is 35 and was never found under format 1. The name is a
 * string value, where ORB_JSON_STR_MAX's 95 holds it. */
#define ORB_GAL_CROPS_VERSION 2
#define ORB_GAL_CROP_ROW_MAX  168
#define ORB_GAL_CROPS_MAX     (64u + (uint32_t)ORB_GAL_MAX_FILES * ORB_GAL_CROP_ROW_MAX)

typedef struct {
    char       name[ORB_GAL_NAME_MAX];
    gal_crop_t crop;                  /* clamped as read; crop.size is the row's size */
} gal_crop_ent_t;

/* rows a parse would keep, or -1 for a document the reader refuses whole. A name that appears
 * twice is counted twice here: an over-count costs a few bytes of PSRAM, an under-count would
 * lose a row, and dedup needs a set this function has no room for. */
int    gal_crops_count(const char *buf, size_t len);
/* parse into ents (at most cap), first row per name wins, sorted by strcmp(name);
 * answers the count kept, or -1 for a refused document (ents untouched past what it wrote) */
int    gal_crops_parse(const char *buf, size_t len, gal_crop_ent_t *ents, int cap);
/* binary search in a sorted table; NULL when name has no row */
const gal_crop_ent_t *gal_crops_lookup(const gal_crop_ent_t *ents, int n, const char *name);
/* the strict domain above */
bool   gal_crop_ok(const gal_crop_t *c);
/* replace or insert (crop != NULL) or remove (crop == NULL) name's row, keeping the table
 * sorted; answers the new count, or -1 (table unchanged) for a name gal_photo_name_ok refuses,
 * a crop gal_crop_ok refuses, or an insert into a full table (n == cap) */
int    gal_crops_put(gal_crop_ent_t *ents, int n, int cap, const char *name, const gal_crop_t *crop);
/* the canonical document; answers its length, or 0 when cap is too small (nothing promised in out) */
size_t gal_crops_emit(const gal_crop_ent_t *ents, int n, char *out, size_t cap);

/* The row for `name`, every value bounded; false (out untouched) when no saved crop counts.
 * The same answer as gal_crops_parse + gal_crops_lookup + the size identity, in one scan that
 * allocates nothing: the routes and the suite use it, the worker reads the table instead. */
bool gal_crop_json_find(const char *buf, size_t len, const char *name, gal_crop_t *out);

/* ---- the merge (design §4's five transitions) ----------------------------------------- */

/* Walk against index in walk order; fills prune with the keys no live row names, and counts in
 * prune->requeue the rows this pass must render again. Answers true when the index moved. */
bool gal_merge(gal_index_t *ix, const gal_walk_t *walk, gal_prune_t *prune);

/* ---- the band (plan §2.2 step 4, design §5.4) ----------------------------------------- */

/* The band's scaled crop rect, its map and its plane; the caller zeroes the plane and acc. */
void gal_band_init(gal_band *b, int orient, int rot, const gal_rect_t *r, int scale,
                   uint16_t plane[ORB_GAL_SIDE * ORB_GAL_SIDE]);

/* One decoded RGB888 block: flush the rows above it, then box its pixels into the band. */
int gal_band_put(gal_band *b, const uint8_t *rgb888, int x0, int y0, int x1, int y1);

/* Every dest row whose source ends at or above src row `upto` is whole: average it out. */
void gal_band_flush(gal_band *b, int upto);

/* The composed EXIF x rot pixel map: dest (dx,dy) of an m-wide square to plane (x,y). */
bool gal_orient_map(int orient, int rot, int m, int dx, int dy, int *x, int *y);

/* Cut the square plane to the disc in place; answers the payload's byte count. */
size_t gal_disc_cut(uint16_t plane[ORB_GAL_SIDE * ORB_GAL_SIDE]);

/* ---- gal2 §4: what a served .disc must weigh, and which rows the app may number ------ */

/* A cache .disc is exactly the header plus the payload: one byte more or less is a USB
 * host's edit, not our render. The ONE spelling of 343,784 — the stat check and every
 * test of it read this line, never the sum. */
bool gal_disc_fits(uint64_t size);

/* The row index of the i-th READY row in rows[0..count) whose album passes the filter, walk
 * order, or -1 when i sits outside them (i < 0 answers the total alone). `album` is gal7-2's
 * selection: -1 counts every READY row, 0..ORB_GAL_ALBUM_MAX-1 counts only the READY rows of
 * that album — a row whose album byte is past `albums` is outside every album and counted by
 * none. When total is not NULL it receives the filtered READY count — the seam
 * orb_photo_ready_count() is answered from. `albums`/`album_n` are the index's album table,
 * read and never touched, and may be NULL/0 for a table-free view. Pure: no card, no
 * allocation, the caller's rows read and never touched. */
int32_t gal_ready_nth(const gal_row_t *rows, uint32_t count, int32_t i, int32_t album,
                      const gal_album_t *albums, uint32_t album_n, int32_t *total);

/* ---- gal8-3: the album routes' edits ---------------------------------------------------- */

/* The served index edited the way the next walk would leave it after a route moved files: an
 * album added (a), renamed (a -> b: its rows re-pathed and re-keyed) or dropped (a, with any rows
 * it still held); a photo's row moved (a -> b, display paths), copied with its status (COPY: its
 * cache came along) or copied PENDING (COPY_BARE). Statuses, fails and walk order stay; the
 * generation moves on success; map[old slot] answers the new slot, 0xFF for one that is gone.
 * Nothing changes on a refusal: BAD (a name the rules refuse, the root), MISSING (no such album
 * or row), EXISTS, FULL (the 16-slot table, or the row cap), LONG (a path past 55 bytes). */
#define GAL_EDIT_ALBUM_ADD     1
#define GAL_EDIT_ALBUM_RENAME  2
#define GAL_EDIT_ALBUM_DROP    3
#define GAL_EDIT_MOVE          4
#define GAL_EDIT_COPY          5
#define GAL_EDIT_COPY_BARE     6
#define GAL_EDIT_OK            0
#define GAL_EDIT_BAD         (-1)
#define GAL_EDIT_FULL        (-2)
#define GAL_EDIT_MISSING     (-3)
#define GAL_EDIT_EXISTS      (-4)
#define GAL_EDIT_LONG        (-5)
int gal_index_edit(gal_index_t *ix, int op, const char *a, const char *b,
                   uint8_t map[ORB_GAL_ALBUM_MAX]);

/* gal8: the album slot a display path belongs to, for a row made outside the walk: 0 for a root
 * photo, the folder's slot when the table holds that folder, album_n (no album) when it does not. */
uint8_t gal_path_album_slot(const gal_index_t *ix, const char *path);

/* crops.json's rows, carried by the same ops (MOVE, COPY: display paths; ALBUM_RENAME: album
 * names, every `a/...` row re-pathed under b, a path that would not fit dropped). Answers the new
 * count, or -1 (bad arguments, no room); *moved the rows carried. */
int gal_crops_carry(gal_crop_ent_t *ents, int n, int cap, int op, const char *a, const char *b,
                    int *moved);

#ifdef __cplusplus
}
#endif
