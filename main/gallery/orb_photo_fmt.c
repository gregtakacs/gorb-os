/* orb_photo_fmt.c — the gallery's formats and decisions, with no card (gal1-design §4, §5).
 *
 * Compiled as it stands by gcc: tools/host_photo_test.py is the proof, and the firmware builds
 * the same bytes into the image. No IDF include reaches in here — the device half (gal1-3/-4)
 * owns the card, the task and the encoder, and calls this file for every decision. The two
 * includes from the tree are orb_disc.h, whose span rule the disc cut uses and never restates,
 * and orb_json.h, whose tokenizer is the only way the crops.json finder reads a document (the
 * same reason the suite compiles main/app/orb_json.c beside this file: no second parser). */
#include "orb_photo_fmt.h"

#include "orb_disc.h"
#include "orb_json.h"                     /* the crops.json finder reads through its tokenizer */

#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

_Static_assert(ORB_GAL_SIDE == ORB_DISC_SIDE, "the gallery's plate is the panel's 466 px disc");
_Static_assert(ORB_GAL_PAYLOAD == 343736u, "design §4: 171,868 RGB565 pixels, no padding");
_Static_assert(GAL_PEEK_SIDE == ORB_GAL_SIDE / 2u + ORB_GAL_SIDE % 2u,
               "gal6 §2: the peek's side is the panel's, halved and rounded up");
_Static_assert(GAL_PEEK_PAYLOAD == 85954u, "gal6 §2: orb_disc_px(233) is 42,977 px, no padding");
_Static_assert(GAL_PEEK_SIDE * GAL_PEEK_SIDE == 54289u,
               "gal_peek_box_down's output is the whole 233 square, not the disc");
_Static_assert(ORB_GAL_REC_BYTES == 80u, "design §4's index.bin record");
_Static_assert(ORB_GAL_BAND_ROWS == 24, "plan §2.2 step 4's band of 24 rows of sums");

/* The FNV-1a 64 basis and prime, the same pair the themes' 12-hex ids use. */
#define FNV_BASIS 14695981039346656037ULL
#define FNV_PRIME 1099511628211ULL

/* FNV-1a 64 over one run of bytes; hash 0 answers a fold of the whole input from its basis. */
uint64_t gal_fnv1a64(const void *data, size_t len, uint64_t hash)
{
    const uint8_t *p = (const uint8_t *)data;
    uint64_t h = hash ? hash : FNV_BASIS;
    for (size_t i = 0; i < len; i++) {
        h ^= (uint64_t)p[i];
        h *= FNV_PRIME;
    }
    return h;
}

/* Design §4's key: 12 lowercase hex of the low 48 bits over name, a NUL, size in decimal, so a
 * rename and a resize both move it. Case-sensitive as the card's listing is. */
void gal_key(const char *name, uint32_t size, char key[ORB_GAL_KEY_HEX + 1])
{
    if (key == NULL) return;
    if (name == NULL) name = "";                /* never answer with a key built from nothing */
    uint64_t h = gal_fnv1a64(name, strlen(name), 0);
    h = gal_fnv1a64("", 1, h);                      /* the NUL between the name and the size */
    char dec[12];
    int n = 0;
    if (size == 0) dec[n++] = '0';
    else {
        char rev[10];
        int r = 0;
        uint32_t v = size;
        while (v) { rev[r++] = (char)('0' + (v % 10u)); v /= 10u; }
        while (r) dec[n++] = rev[--r];
    }
    h = gal_fnv1a64(dec, (size_t)n, h);
    snprintf(key, ORB_GAL_KEY_HEX + 1, "%012llx", (unsigned long long)(h & 0xFFFFFFFFFFFFULL));
}

/* crc32, the reflected IEEE form (zlib's): the header's and the index's one checksum. */
static uint32_t gal_crc32(const uint8_t *p, size_t n)
{
    uint32_t c = 0xFFFFFFFFu;
    for (size_t i = 0; i < n; i++) {
        c ^= p[i];
        for (int k = 0; k < 8; k++)
            c = (c >> 1) ^ (0xEDB88320u & (uint32_t)-(int32_t)(c & 1u));
    }
    return ~c;
}

static uint32_t rd32(const uint8_t *p)
{
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

static void wr32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); p[2] = (uint8_t)(v >> 16); p[3] = (uint8_t)(v >> 24);
}

static uint16_t rd16(const uint8_t *p) { return (uint16_t)((uint32_t)p[0] | (uint32_t)p[1] << 8); }
static void wr16(uint8_t *p, uint16_t v) { p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); }
static void wrf32(uint8_t *p, float f) { uint32_t u; memcpy(&u, &f, 4); wr32(p, u); }
static float rdf32(const uint8_t *p) { uint32_t u = rd32(p); float f; memcpy(&f, &u, 4); return f; }

/* The gallery's photo name rule (plan §0.1 ruling 20): the file manager's segment rule
 * (orb_sd.c fm_seg_ok_read, ruling D39), so the names a camera or a Windows copy writes —
 * "IMG 1.jpg", "IMG_1234 (1).jpg" — are photos, not silently skipped. Accepted: 1..55 bytes
 * (the index record's 56-byte field and its NUL) of printable ASCII, no leading '.', none of
 * the characters FAT forbids, no '/', and no trailing ' ' or '.' — FatFs snips those off a
 * name it looks up, so "a.jpg " would open "a.jpg", another photo. No high bytes: the volume
 * mounts CP437, so an accented name is not the name on the card. The set leaves out '"', '\\'
 * and the controls, so a photo name never needs escaping in crops.json or the list's JSON.
 * Themes and apps keep the store's stricter orb_sd_name_ok; cache files are keys, which pass
 * both. */
#define GAL_NAME_MAX 55
bool gal_photo_name_ok(const char *name)
{
    if (name == NULL || name[0] == '\0' || name[0] == '.') return false;
    size_t n = 0;
    for (const char *p = name; *p; ++p, ++n) {
        if (n >= GAL_NAME_MAX) return false;
        const unsigned char c = (unsigned char)*p;
        if (c < 0x20 || c > 0x7E) return false;          /* controls, DEL, CP437's high half */
        if (c == '/' || c == '\\' || c == ':' || c == '*' || c == '?' ||
            c == '"' || c == '<' || c == '>' || c == '|') return false;
    }
    const char last = name[n - 1];
    return last != ' ' && last != '.';
}

/* gal8-3: a photo's DISPLAY PATH, the name a row, a crops row and the key carry (gal7-design
 * §11.3, the pick that stands): the bare file name for a root photo, `<album>/<name>` for a
 * folder's. Each half passes the name rule above on its own — so no `..`, no leading or doubled
 * slash, no second level — and the whole is still the 55 bytes index.bin's field holds: a folder
 * photo whose path does not fit is counted with the unnamed, the way a long name always was. */
bool gal_photo_path_ok(const char *path)
{
    if (path == NULL) return false;
    const size_t n = strnlen(path, ORB_GAL_NAME_MAX);      /* bounded: a record need not end */
    if (n > GAL_NAME_MAX) return false;
    const char *slash = memchr(path, '/', n);
    if (slash == NULL) return gal_photo_name_ok(path);
    const size_t al = (size_t)(slash - path);        /* 0: an empty folder half, refused below */
    char album[ORB_GAL_NAME_MAX];
    memcpy(album, path, al);
    album[al] = '\0';
    return gal_photo_name_ok(album) && gal_photo_name_ok(slash + 1);
}

/* The display path of `name` in `album` ("" is the root), or false with out empty. */
bool gal_photo_path(const char *album, const char *name, char out[ORB_GAL_NAME_MAX])
{
    if (out == NULL) return false;
    out[0] = '\0';
    if (album == NULL || name == NULL || !gal_photo_name_ok(name)) return false;
    if (album[0] != '\0' && !gal_photo_name_ok(album)) return false;
    const int n = album[0] ? snprintf(out, ORB_GAL_NAME_MAX, "%s/%s", album, name)
                           : snprintf(out, ORB_GAL_NAME_MAX, "%s", name);
    if (n <= 0 || n > GAL_NAME_MAX) { out[0] = '\0'; return false; }
    return true;
}

/* gal8 (owner, 2026-11-20: a 53-byte name would not move into Timi): `leaf` as it may stand in
 * `album`. n == 1 and the path fits: the name unchanged. Otherwise the stem is cut so that
 * `<album>/<stem>[ (n)]<ext>` is the 55 bytes index.bin holds, the extension (the last dot on)
 * kept whole and the cut stem shedding any trailing space or dot the name rule forbids. False,
 * out "", when no stem of one byte fits (an album name near the limit) or the result is not a
 * photo name. */
bool gal_fit_leaf(const char *album, const char *leaf, int n, char out[ORB_GAL_NAME_MAX])
{
    if (out == NULL) return false;
    out[0] = '\0';
    if (album == NULL || leaf == NULL || n < 1 || n > 999 || !gal_photo_name_ok(leaf)) return false;
    const size_t al = strlen(album), ll = strlen(leaf);
    if (al > 0 && !gal_photo_name_ok(album)) return false;
    const size_t pre = al ? al + 1 : 0;
    if (n == 1 && pre + ll <= GAL_NAME_MAX) {
        memcpy(out, leaf, ll + 1);
        return true;
    }
    const char *dot = strrchr(leaf, '.');
    const size_t el = (dot != NULL && dot != leaf) ? strlen(dot) : 0;
    char tail[24];
    const int tl = n > 1 ? snprintf(tail, sizeof tail, " (%d)", n) : 0;
    if (tl < 0) return false;
    if (n == 1) tail[0] = '\0';
    if (pre + el + (size_t)tl + 1 > GAL_NAME_MAX) return false;
    size_t sl = ll - el;
    const size_t room = GAL_NAME_MAX - pre - el - (size_t)tl;
    if (sl > room) sl = room;
    while (sl > 0 && (leaf[sl - 1] == ' ' || leaf[sl - 1] == '.')) sl--;
    if (sl == 0) return false;
    char b[ORB_GAL_NAME_MAX];
    memcpy(b, leaf, sl);
    memcpy(b + sl, tail, (size_t)tl);
    memcpy(b + sl + (size_t)tl, leaf + ll - el, el);
    b[sl + (size_t)tl + el] = '\0';
    if (!gal_photo_name_ok(b)) return false;
    memcpy(out, b, strlen(b) + 1);
    return true;
}

void gal_sheet_rec_pack(uint8_t hdr[ORB_GAL_SHEET_HDR], const char key[ORB_GAL_KEY_HEX + 1],
                        uint16_t len)
{
    hdr[0] = 'T';
    hdr[1] = 'H';
    memcpy(hdr + 2, key, ORB_GAL_KEY_HEX);
    hdr[14] = (uint8_t)(len & 0xFF);
    hdr[15] = (uint8_t)(len >> 8);
}

bool gal_sheet_rec_parse(const uint8_t hdr[ORB_GAL_SHEET_HDR], char key[ORB_GAL_KEY_HEX + 1],
                         uint16_t *len)
{
    if (hdr[0] != 'T' || hdr[1] != 'H') return false;
    for (int i = 0; i < ORB_GAL_KEY_HEX; i++) {
        const uint8_t c = hdr[2 + i];
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false;
    }
    const uint16_t n = (uint16_t)(hdr[14] | (uint16_t)hdr[15] << 8);
    if (n == 0 || n > ORB_GAL_SHEET_REC_MAX) return false;
    memcpy(key, hdr + 2, ORB_GAL_KEY_HEX);
    key[ORB_GAL_KEY_HEX] = '\0';
    *len = n;
    return true;
}

/* ---- the sniff (design §5.1-2) -------------------------------------------------------- */

/* One JPEG segment walk over a head: the answer is the marker at the cursor, the flags what it
 * saw, and the cursor where it stopped. Standalone markers carry no length; everything after
 * SOS is entropy-coded data the walk must not read as segments. Design §5.2. */
static size_t seg_walk(const uint8_t *p, size_t n, unsigned *flags, unsigned *marker, int *done)
{
    size_t i = 2;                                    /* past SOI, the caller checked it */
    if (flags) *flags = 0;
    if (marker) *marker = 0;
    if (done) *done = 0;
    while (i + 4 <= n) {
        if (p[i] != 0xFF) break;                     /* desynced: what it saw stands */
        const unsigned m = p[i + 1];
        if (m == 0x00 || m == 0xFF) { i += 1; continue; }        /* fill / stuffed byte */
        if (m == 0xD9) { if (done) *done = 1; break; }           /* EOI: the head is whole */
        if (m == 0xDA) {                                           /* SOS: the scan starts */
            if (flags) *flags |= GAL_M_SOS;
            if (marker) *marker = m;
            if (done) *done = 1;
            break;
        }
        if (m == 0x01 || (m >= 0xD0 && m <= 0xD7)) { i += 2; continue; }   /* no length */
        const size_t L = ((size_t)p[i + 2] << 8) | (size_t)p[i + 3];
        if (marker) *marker = m;
        if (m == 0xC0 || m == 0xC1) { if (flags) *flags |= GAL_M_BASELINE; }
        else if (m == 0xC2) { if (flags) *flags |= GAL_M_PROGRESSIVE; }
        else if (m >= 0xC9 && m <= 0xCB) { if (flags) *flags |= GAL_M_UNSUPPORTED; }
        if (L < 2) break;                            /* a length that is not a length */
        i += 2 + L;
    }
    return i;
}

/* Design §5.2's flag set, from one segment walk; what the head did not reach stays clear. */
int gal_jpeg_markers(const uint8_t *p, size_t n, unsigned *flags)
{
    unsigned marker = 0;
    int done = 0;
    if (flags) *flags = 0;
    if (!p || n < 2 || p[0] != 0xFF || p[1] != 0xD8) return 0;
    seg_walk(p, n, flags, &marker, &done);
    (void)marker;
    return done;
}

/* Design §5.1: the EXIF orientation (tag 0x0112 in IFD0) off the first piece — the bench's
 * jb_orient generalised to every IFD0 tag row with each read bounded against the buffer passed.
 * Answers 1..8, and 1 for absent, unreadable or out of range: never 0, never above 8. */
int gal_exif_orient(const uint8_t *p, size_t n)
{
    if (!p || n < 2 || p[0] != 0xFF || p[1] != 0xD8) return 1;
    size_t i = 2;
    while (i + 4 <= n && p[i] == 0xFF) {
        const uint8_t m = p[i + 1];
        const size_t L = ((size_t)p[i + 2] << 8) | (size_t)p[i + 3];
        if (m == 0x01 || (m >= 0xD0 && m <= 0xD7)) { i += 2; continue; }
        if (m == 0xDA || m == 0xD9) break;
        if (m == 0xE1 && L >= 14 && i + 10 + 8 <= n && !memcmp(p + i + 4, "Exif\0\0", 6)) {
            const uint8_t *t = p + i + 10;
            /* The TIFF block runs to the segment's end, or to the buffer's if the piece cut it. */
            const size_t tn = (i + 2 + L <= n) ? (L - 8) : (n - i - 10);
            const bool le = t[0] == 'I';
            if (!(le || (t[0] == 'M' && t[1] == 'M'))) return 1;
            #define U16(o) (le ? (uint32_t)t[o] | (uint32_t)t[(o) + 1] << 8 : (uint32_t)t[o] << 8 | t[(o) + 1])
            #define U32(o) (le ? U16(o) | U16((o) + 2) << 16 : U16(o) << 16 | U16((o) + 2))
            if (U16(2) != 0x2A) return 1;                    /* the TIFF magic: not readable */
            /* Subtractions only: on the orb size_t is 32 bits, so `ifd + 2` wraps for an
             * offset near 4 GB and would pass a `> tn` test. */
            const size_t ifd = U32(4);
            if (ifd > tn || tn - ifd < 2) return 1;
            const uint32_t cnt = U16(ifd);
            for (uint32_t e = 0; e < cnt; e++) {
                const size_t room = tn - ifd - 2;
                if ((size_t)e > room / 12 || room - (size_t)e * 12 < 12) break;   /* past the piece */
                const size_t o = ifd + 2 + (size_t)e * 12;
                if (U16(o) == 0x0112) {
                    const int v = (int)U16(o + 8);
                    return v >= 1 && v <= 8 ? v : 1;
                }
            }
            #undef U16
            #undef U32
            return 1;
        }
        if (L < 2) break;
        i += 2 + L;
    }
    return 1;
}

/* Design §5.2's table, entry by entry: what the head says first, tjpgd's code for the rest.
 * An unknown JDR_* code is a read failure, which is retryable rather than a verdict. */
gal_reason_t gal_classify(int jd_rc, const uint8_t *head, size_t n)
{
    if (!head || n < 2 || head[0] != 0xFF || head[1] != 0xD8) {
        /* Named here for the log's sake; every one of them, and anything else, is not a JPEG. */
        return GAL_R_NOT_JPEG;
    }
    unsigned flags = 0;
    gal_jpeg_markers(head, n, &flags);
    if (flags & GAL_M_PROGRESSIVE) return GAL_R_PROGRESSIVE;
    if (flags & GAL_M_UNSUPPORTED) return GAL_R_UNSUPPORTED_JPEG;
    switch (jd_rc) {
    case 0:  return GAL_R_NONE;                   /* JDR_OK */
    case 7:                                        /* JDR_FMT2: right format, not supported */
    case 8:  return GAL_R_UNSUPPORTED_JPEG;       /* JDR_FMT3: not a supported standard */
    case 2:                                        /* JDR_INP: the stream ended wrong */
    case 6:  return GAL_R_TRUNC;                  /* JDR_FMT1: damaged data */
    case 1:                                        /* JDR_INTR */
    case 3:                                        /* JDR_MEM1 */
    case 4:                                        /* JDR_MEM2 */
    case 5:  return GAL_R_READ;                   /* JDR_PAR */
    default: return GAL_R_READ;
    }
}

/* ---- the geometry (design §5.3, §5.5) ------------------------------------------------- */

static const uint8_t GAL_E[8][3] = {   /* EXIF 1..8, the display from the stored pixels */
    { 0, 0, 0 }, { 0, 1, 0 }, { 0, 1, 1 }, { 0, 0, 1 },
    { 1, 1, 1 }, { 1, 1, 0 }, { 1, 0, 0 }, { 1, 0, 1 },
};
static const uint8_t GAL_R[4][3] = {   /* rot 0..3, quarter-turns clockwise */
    { 0, 0, 0 }, { 1, 1, 0 }, { 0, 1, 1 }, { 1, 0, 1 },
};

/* One symmetry undone on a point in fractions of its frame: the flips first (they were
 * applied last), then the transpose. */
static void gal_sym_undo(const uint8_t *t, float *x, float *y)
{
    const float vx = t[1] ? 1.0f - *x : *x, vy = t[2] ? 1.0f - *y : *y;
    *x = t[0] ? vy : vx;
    *y = t[0] ? vx : vy;
}

/* Design §5.3's crop: the square is the short side over the zoom, centred at (cx, cy) and SLID
 * fully inside the frame, so the square never shrinks and the zoom the page shows never lies.
 * Plan §2.5: (cx, cy) sit on the photo as the editor shows it, the EXIF-rotated original turned
 * by rot. A square stays a square under all eight symmetries, so only the centre needs undoing:
 * the editor's turn, then the EXIF map, back to fractions of the stored frame. */
bool gal_crop_rect(const gal_crop_t *c, int orient, uint32_t w, uint32_t h, gal_rect_t *out)
{
    if (!c || !out || w == 0 || h == 0) return false;
    if (orient < 1 || orient > 8) orient = 1;
    float zoom = c->zoom;
    if (!(zoom >= 1.0f)) zoom = 1.0f;                       /* NaN and a hand-edited 0 both */
    if (zoom > 16.0f) zoom = 16.0f;                         /* refuse to derive geometry from 0 */
    const uint32_t shortside = w < h ? w : h;
    uint32_t side = (uint32_t)((float)shortside / zoom + 0.5f);
    if (side < 1) side = 1;
    if (side > shortside) side = shortside;
    float cx = c->cx, cy = c->cy;
    if (!(cx >= 0.0f) || cx > 1.0f) cx = 0.5f;              /* clamped, NaN to the centre */
    if (!(cy >= 0.0f) || cy > 1.0f) cy = 0.5f;
    gal_sym_undo(GAL_R[((c->rot % 4) + 4) % 4], &cx, &cy);
    gal_sym_undo(GAL_E[orient - 1], &cx, &cy);
    int64_t x = (int64_t)(cx * (float)w + 0.5f) - (int64_t)(side / 2);
    int64_t y = (int64_t)(cy * (float)h + 0.5f) - (int64_t)(side / 2);
    if (x < 0) x = 0;
    if (x + (int64_t)side > (int64_t)w) x = (int64_t)w - (int64_t)side;
    if (y < 0) y = 0;
    if (y + (int64_t)side > (int64_t)h) y = (int64_t)h - (int64_t)side;
    out->w = (int32_t)side;
    out->h = (int32_t)side;
    out->x = (int32_t)x;
    out->y = (int32_t)y;
    return true;
}

/* Plan §2.2 step 3 / design §5.3: the largest tjpgd scale — the most decimation — whose rect
 * still spans 466 px on both axes, so the band always gets a square at least the disc's side.
 * -1 when even scale 0 misses: the caller records TOO_SMALL rather than decoding a blur. */
int gal_scale_for(uint32_t rw, uint32_t rh)
{
    for (int s = 3; s >= 0; s--)
        if ((rw >> s) >= ORB_GAL_SIDE && (rh >> s) >= ORB_GAL_SIDE) return s;
    return -1;
}

/* Design §5.5 / §4 item 6: (c)'s geometry. Fit the long side into 1024 — the 1863-wide bench
 * frame made a 409 KB preview — floor the width to the multiple of 16 the encoder needs (an odd
 * width moved 1.8 KB of internal RAM at open), and round the height up to whole rows. False is
 * (c) refused: a frame with nothing left to floor to could not hold a 466 crop anyway. */
bool gal_preview_geom(uint32_t fw, uint32_t fh, gal_prev_t *out)
{
    if (!out || fw == 0 || fh == 0) return false;
    const uint32_t long_side = fw > fh ? fw : fh;
    uint32_t w = fw, h = fh;
    if (long_side > ORB_GAL_PREV_MAX) {
        w = (uint32_t)(((uint64_t)fw * ORB_GAL_PREV_MAX) / long_side);                    /* floor */
        h = (uint32_t)((((uint64_t)fh * ORB_GAL_PREV_MAX) + long_side - 1) / long_side); /* ceil */
    }
    w &= ~15u;                                                  /* the encoder's own rule */
    h &= ~15u;   /* and height too: a preview whose height is not a multiple of 16 came out of the
                  * block encoder with garbage chroma (a different tint each run: every landscape
                  * photo's preview, 1024x772 and 1024x683, on Gold 2026-11-19), while every height
                  * that was a multiple of 16 encoded clean. At most 15 rows of 1024: the boxes
                  * absorb it. */
    if (w < 16 || h < 16) return false;
    out->width = (int32_t)w;
    out->height = (int32_t)h;
    out->strip_bytes = (int32_t)(w * 16u * 3u);
    return true;
}

/* Plan §2.2 step 4's strip, resized: box-average `rows` RGB888 rows of a `sw`-wide frame into
 * the `dw` x `dh` block of the preview's target rows, over the caller's buffers only. An equal
 * width and height copies, which is the bench's path; a wider source averages its own boxes. */
void gal_prev_strip_fit(const uint8_t *src, int sw, int rows, uint8_t *dst, int dw, int dh)
{
    if (!src || !dst || sw <= 0 || dw <= 0 || rows <= 0 || dh <= 0) return;
    if (dh > rows) dh = rows;                       /* never invent rows the decode did not pass */
    for (int y = 0; y < dh; y++) {
        int ys = (int)((int64_t)y * rows / dh);
        int ye = (int)((int64_t)(y + 1) * rows / dh);
        if (ye <= ys) ye = ys + 1;
        if (ye > rows) ye = rows;
        uint8_t *o = dst + (size_t)y * (size_t)dw * 3;
        for (int x = 0; x < dw; x++) {
            int xs = (int)((int64_t)x * sw / dw);
            int xe = (int)((int64_t)(x + 1) * sw / dw);
            if (xe <= xs) xe = xs + 1;
            if (xe > sw) xe = sw;
            unsigned r = 0, g = 0, b = 0, n = 0;
            for (int sy = ys; sy < ye; sy++) {
                const uint8_t *p = src + (size_t)sy * (size_t)sw * 3 + (size_t)xs * 3;
                for (int sx = xs; sx < xe; sx++, p += 3) { r += p[0]; g += p[1]; b += p[2]; n++; }
            }
            o[x * 3] = (uint8_t)(r / n);
            o[x * 3 + 1] = (uint8_t)(g / n);
            o[x * 3 + 2] = (uint8_t)(b / n);
        }
    }
}

/* ---- the (b) header (design §4) ------------------------------------------------------- */

/* Design §4's 48 bytes, little endian: the pixel dump's whole identity, so every staleness
 * check happens off the first 48 bytes before the pixels reach the glass. The floats go and
 * come by their exact bits, which is what makes a save that round-trips cost no re-render. */
void gal_disc_hdr_pack(uint8_t h[ORB_GAL_HDR_BYTES], const gal_hdr_fields *f)
{
    if (!h || !f) return;
    memset(h, 0, ORB_GAL_HDR_BYTES);
    memcpy(h, "GAL1", 4);
    h[4] = 1;                                          /* the format, and the only one yet */
    h[5] = (uint8_t)(f->scale <= 3 ? f->scale : 3);
    wr16(h + 6, f->side ? f->side : ORB_GAL_SIDE);
    wr32(h + 8, f->payload ? f->payload : ORB_GAL_PAYLOAD);
    wr32(h + 12, f->size);
    wr32(h + 16, f->sw);
    wr32(h + 20, f->sh);
    wrf32(h + 24, f->crop.cx);
    wrf32(h + 28, f->crop.cy);
    wrf32(h + 32, f->crop.zoom);
    h[36] = (uint8_t)(f->crop.rot & 3);
    h[37] = (uint8_t)(f->orient >= 1 && f->orient <= 8 ? f->orient : 1);
    h[38] = (uint8_t)(f->flags & 1u);
    wr32(h + 40, gal_crc32(h, 40));                     /* the header alone, not the pixels */
}

/* The read side of the same table, told which plate to expect at 6..12: a file that is not a
 * v1 disc of this kind, with its payload counted exact, reads as nothing. */
static bool hdr_parse_core(const uint8_t h[ORB_GAL_HDR_BYTES], gal_hdr_fields *f,
                           uint16_t side, uint32_t payload)
{
    if (!h || !f) return false;
    if (memcmp(h, "GAL1", 4) || h[4] != 1) return false;
    if (h[5] > 3) return false;
    if (rd16(h + 6) != side) return false;
    if (rd32(h + 8) != payload) return false;
    if (h[37] < 1 || h[37] > 8) return false;
    if (h[39] || rd32(h + 44)) return false;            /* the reserved bytes stay 0 */
    if (rd32(h + 40) != gal_crc32(h, 40)) return false;
    memset(f, 0, sizeof *f);
    f->scale = h[5];
    f->side = rd16(h + 6);
    f->payload = rd32(h + 8);
    f->size = rd32(h + 12);
    f->sw = rd32(h + 16);
    f->sh = rd32(h + 20);
    f->crop.cx = rdf32(h + 24);
    f->crop.cy = rdf32(h + 28);
    f->crop.zoom = rdf32(h + 32);
    f->crop.rot = h[36] & 3;
    f->crop.size = f->size;
    f->orient = (int8_t)h[37];
    f->flags = h[38];
    f->crop.auto_crop = (h[38] & 1u) != 0;
    return true;
}

/* A .disc is a v1 466 disc with its payload counted exact; anything else reads as nothing
 * and the caller falls back to (a). */
bool gal_disc_hdr_parse(const uint8_t h[ORB_GAL_HDR_BYTES], gal_hdr_fields *f)
{
    return hdr_parse_core(h, f, ORB_GAL_SIDE, ORB_GAL_PAYLOAD);
}

/* The .peek's read side: the same table, the peek's own side and payload. A .disc whose
 * header is perfectly valid answers false here — that is what stops the quick-look arm
 * from putting a plate's pixels through the peek's expand, double and cut. */
bool gal_peek_hdr_parse(const uint8_t h[ORB_GAL_HDR_BYTES], gal_hdr_fields *f)
{
    return hdr_parse_core(h, f, GAL_PEEK_SIDE, GAL_PEEK_PAYLOAD);
}

/* The peek's 48 bytes: pack writes f->side and f->payload when it is given them, so the
 * peek's own pack forces the peek's pair on a copy — one table, and no caller of either
 * pack can write the wrong geometry by hand. */
void gal_peek_hdr_pack(uint8_t h[ORB_GAL_HDR_BYTES], const gal_hdr_fields *f)
{
    if (!h || !f) return;
    gal_hdr_fields g = *f;
    g.side = GAL_PEEK_SIDE;
    g.payload = GAL_PEEK_PAYLOAD;
    gal_disc_hdr_pack(h, &g);
}

/* Design §4's staleness verdict: the original's size, or any bit of the crop the render echo
 * carries. A header that will not parse is stale by definition — it is not this photo's render. */
bool gal_disc_stale(const uint8_t h[ORB_GAL_HDR_BYTES], uint32_t size, const gal_crop_t *crop)
{
    gal_hdr_fields f;
    if (!gal_disc_hdr_parse(h, &f)) return true;
    if (f.size != size) return true;
    if (!crop) return false;
    gal_crop_t want = *crop;
    if (want.auto_crop) { want.cx = 0.5f; want.cy = 0.5f; want.zoom = 1.0f; want.rot = 0; }
    else if (want.rot & ~3) want.rot &= 3;
    if ((f.flags & 1u) != (want.auto_crop ? 1u : 0u)) return true;
    return f.crop.cx != want.cx || f.crop.cy != want.cy || f.crop.zoom != want.zoom ||
           (f.crop.rot & 3) != (want.rot & 3);
}

/* ---- index.bin (design §4, format 2: gal7 design §2) ------------------------------------ */

/* Every table slot below `n` is a name gal_photo_name_ok accepts (ruling 25: the folder's name
 * verbatim under ruling 20's rule — no second rule is invented), unique and in strcmp order,
 * NUL-padded inside its 56; slot 0 is the root album's empty name; and the used names fit the
 * table's bytes. The same rule pack refuses and unpack demands. */
static bool albums_table_ok(const gal_album_t *albums, uint32_t n)
{
    if (!albums || n < 1 || n > ORB_GAL_ALBUM_MAX) return false;
    if (albums[0].name[0] != '\0') return false;
    size_t bytes = 1;
    for (uint32_t i = 1; i < n; i++) {
        if (!gal_photo_name_ok(albums[i].name)) return false;
        if (i > 1 && strcmp(albums[i - 1].name, albums[i].name) >= 0) return false;
        bytes += strlen(albums[i].name) + 1;
    }
    return bytes <= ORB_GAL_ALBUM_TABLE_BYTES;
}

/* Design §4's offsets, honoured to the byte: magic, count, generation, record bytes, crc over
 * the record block, the walk cap in force, and the format byte with its flags at 24. Format 2
 * adds the album count at 26 and the name table behind the records. */
size_t gal_index_size(const gal_index_t *ix)
{
    if (!ix || !ix->rows || ix->count > ix->cap || ix->count > ORB_GAL_MAX_FILES) return 0;
    if (!albums_table_ok(ix->albums, ix->album_n)) return 0;
    return 32 + (size_t)ix->count * ORB_GAL_REC_BYTES +
           (size_t)(ix->album_n - 1) * ORB_GAL_NAME_MAX;
}

/* The whole file, or 0 when it does not fit the caller's buffer or carries a row the card's own
 * validators would refuse: a name that cannot be a FATFS name never goes into the index, and
 * neither (gal7-2) does a row that names an album the table does not hold or an album table
 * that breaks its own rule. */
size_t gal_index_pack(const gal_index_t *ix, uint8_t *buf, size_t cap)
{
    const size_t need = gal_index_size(ix);
    if (!need || !buf || cap < need) return 0;
    memset(buf, 0, need);
    for (uint32_t i = 0; i < ix->count; i++) {
        const gal_row_t *r = ix->rows + i;
        if (!gal_photo_path_ok(r->name) || strlen(r->key) != ORB_GAL_KEY_HEX) return 0;
        if (r->album >= ix->album_n) return 0;              /* every row owns a listed album */
    }
    memcpy(buf, "GALI", 4);
    wr32(buf + 4, ix->count);
    wr32(buf + 8, ix->generation);
    wr32(buf + 12, ORB_GAL_REC_BYTES);
    wr32(buf + 20, ix->walk_cap ? ix->walk_cap : ORB_GAL_MAX_FILES);
    buf[24] = (uint8_t)ORB_GAL_FMT_VERSION;                 /* format */
    buf[25] = 0;                                            /* no flags */
    wr16(buf + 26, (uint16_t)ix->album_n);                  /* album table's slot count */
    uint8_t *rec = buf + 32;
    for (uint32_t i = 0; i < ix->count; i++, rec += ORB_GAL_REC_BYTES) {
        const gal_row_t *r = ix->rows + i;
        memcpy(rec, r->name, strlen(r->name));            /* NUL-padded to 56 */
        wr32(rec + 56, r->size);
        memcpy(rec + 60, r->key, ORB_GAL_KEY_HEX);
        rec[73] = r->status;
        rec[74] = r->reason;
        rec[75] = r->fails;
        rec[76] = r->album;                               /* gal7-2: the byte 76 album */
    }
    /* The name table: slot 0's root is all zeros and needs no bytes; names 1.. follow in
     * name order, each NUL-padded to a full 56. */
    uint8_t *tbl = buf + 32 + (size_t)ix->count * ORB_GAL_REC_BYTES;
    for (uint32_t i = 1; i < ix->album_n; i++, tbl += ORB_GAL_NAME_MAX) {
        memcpy(tbl, ix->albums[i].name, strlen(ix->albums[i].name));
    }
    wr32(buf + 16, gal_crc32(buf + 32, need - 32));       /* crc covers records AND table */
    return need;
}

/* The load path's bounds, every one: this file lives on a card a USB host can rewrite. A
 * refusal leaves the caller's struct untouched, so the caller falls back to an empty index —
 * a full re-walk, not a brick (design §4, §8). Format 2's refusals, each of which sends the
 * loader to the re-walk branch: a version byte that is not 2 or a flag that is set; an album
 * count outside 1..ORB_GAL_ALBUM_MAX or reserved bytes at 28 that are not zero; a length that
 * is not exactly the records plus 56·(album_n−1); a name table that breaks its rule (an empty
 * stored slot, an illegal or duplicate or unsorted name, padding bytes that are not NUL); and a
 * row whose album byte names a slot the table does not hold. */
bool gal_index_unpack(const uint8_t *buf, size_t len, gal_index_t *ix, uint32_t cap)
{
    if (!buf || !ix || !ix->rows || !ix->albums || cap == 0) return false;
    if (cap > ORB_GAL_MAX_FILES) cap = ORB_GAL_MAX_FILES;
    if (len < 32) return false;
    if (memcmp(buf, "GALI", 4)) return false;
    if (buf[24] != ORB_GAL_FMT_VERSION || buf[25] != 0) return false;   /* v2, no flags */
    if (rd16(buf + 28) != 0) return false;                    /* reserved at 28 stays 0 */
    const uint32_t album_n = rd16(buf + 26);
    if (album_n < 1 || album_n > ORB_GAL_ALBUM_MAX) return false;
    const uint32_t cnt = rd32(buf + 4);
    if (cnt > cap || cnt > ORB_GAL_MAX_FILES) return false;
    if (rd32(buf + 12) != ORB_GAL_REC_BYTES) return false;
    const size_t need = 32 + (size_t)cnt * ORB_GAL_REC_BYTES +
                        (size_t)(album_n - 1) * ORB_GAL_NAME_MAX;
    if (len != need) return false;                       /* truncated or trailing junk */
    if (rd32(buf + 16) != gal_crc32(buf + 32, need - 32)) return false;
    /* The name table, before any row reads it: the stored slots are names 1..,
     * each legal, unique and in strcmp order, every byte past a name NUL to the
     * slot's end. The root album is the absence of a name, not a stored one.
     * Checked off the blob, so a refusal still leaves the struct untouched. */
    const uint8_t *tbl = buf + 32 + (size_t)cnt * ORB_GAL_REC_BYTES;
    for (uint32_t a = 1; a < album_n; a++) {
        const uint8_t *slot = tbl + (size_t)(a - 1) * ORB_GAL_NAME_MAX;
        if (slot[ORB_GAL_NAME_MAX - 1]) return false;        /* no name, however long, is cut */
        size_t nl = 0;
        while (nl < ORB_GAL_NAME_MAX - 1 && slot[nl] != 0) nl++;
        for (size_t k = nl; k < ORB_GAL_NAME_MAX; k++)
            if (slot[k] != 0) return false;                  /* padding is NUL, never junk */
        char nm[ORB_GAL_NAME_MAX];
        memcpy(nm, slot, nl);
        nm[nl] = 0;
        if (nl == 0 || !gal_photo_name_ok(nm)) return false; /* ruling 25: the photo rule, reused;
                                                                the root's own emptiness is not stored */
        if (a > 1) {
            const uint8_t *prev = tbl + (size_t)(a - 2) * ORB_GAL_NAME_MAX;
            if (strcmp((const char *)prev, nm) >= 0) return false;  /* duplicate or unsorted */
        }
    }
    for (uint32_t i = 0; i < cnt; i++) {                  /* validate, then fill: no partial */
        const uint8_t *rec = buf + 32 + (size_t)i * ORB_GAL_REC_BYTES;
        if (rec[ORB_GAL_NAME_MAX - 1] || !gal_photo_path_ok((const char *)rec)) return false;
        if (rec[72] != 0) return false;
        for (int k = 0; k < ORB_GAL_KEY_HEX; k++) {
            const uint8_t c = rec[60 + k];
            if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false;
        }
        if (rec[73] > GAL_PARKED || rec[74] > GAL_R_WRITE || rec[76] >= (uint8_t)album_n ||
            rec[77] || rec[78] || rec[79]) return false;
    }
    ix->count = cnt;
    ix->generation = rd32(buf + 8);
    ix->walk_cap = rd32(buf + 20);
    ix->cap = cap;
    ix->format = 2;
    memset(ix->albums, 0, sizeof(gal_album_t) * ORB_GAL_ALBUM_MAX);
    ix->album_n = album_n;
    for (uint32_t a = 1; a < album_n; a++) {
        const uint8_t *slot = tbl + (size_t)(a - 1) * ORB_GAL_NAME_MAX;
        memcpy(ix->albums[a].name, slot, strlen((const char *)slot));
    }
    for (uint32_t i = 0; i < cnt; i++) {
        const uint8_t *rec = buf + 32 + (size_t)i * ORB_GAL_REC_BYTES;
        gal_row_t *r = ix->rows + i;
        memset(r, 0, sizeof *r);
        memcpy(r->name, rec, strlen((const char *)rec));
        r->size = rd32(rec + 56);
        memcpy(r->key, rec + 60, ORB_GAL_KEY_HEX);
        r->status = rec[73];
        r->reason = rec[74];
        r->fails = rec[75];
        r->album = rec[76];
    }
    return true;
}

/* The migration probe (gal7 §2): the format byte of a plausible cache, without trusting
 * anything else. 1 or 2 only for a blob that wears our magic, a zero flags byte at 25 and a
 * length of at least a header; 0 for everything else, which the loader reads as
 * "no cache, walk". The full validation stays gal_index_unpack's job — this only says which
 * migration branch the load path takes. */
int gal_index_fmt_of(const uint8_t *buf, size_t len)
{
    if (!buf || len < 32) return 0;
    if (memcmp(buf, "GALI", 4)) return 0;
    if (buf[25] != 0) return 0;
    if (buf[24] == 1 || buf[24] == (uint8_t)ORB_GAL_FMT_VERSION) return buf[24];
    return 0;
}

/* The v1 reader, kept only for the migration's upgrade branch (gal7 §2.2): the
 * format-1 bounds, byte for byte what gal_index_unpack held before albums —
 * version 1, no flags, exact 32+80·count, reserved zero at 76..79 — applied to
 * a blob gal_index_fmt_of already called v1. Every row lands on album 0 and
 * the table holds the root alone, which is what a v2 index says about a card
 * with no folders; the generation and walk_cap load as v1 read them. A
 * refusal touches nothing, as ever. */
bool gal_index_unpack_v1(const uint8_t *buf, size_t len, gal_index_t *ix, uint32_t cap)
{
    if (!buf || !ix || !ix->rows || !ix->albums || cap == 0) return false;
    if (cap > ORB_GAL_MAX_FILES) cap = ORB_GAL_MAX_FILES;
    if (len < 32) return false;
    if (memcmp(buf, "GALI", 4)) return false;
    if (buf[24] != 1 || buf[25] != 0) return false;       /* v1, no flags */
    const uint32_t cnt = rd32(buf + 4);
    if (cnt > cap || cnt > ORB_GAL_MAX_FILES) return false;
    if (rd32(buf + 12) != ORB_GAL_REC_BYTES) return false;
    const size_t need = 32 + (size_t)cnt * ORB_GAL_REC_BYTES;
    if (len != need) return false;
    if (rd32(buf + 16) != gal_crc32(buf + 32, need - 32)) return false;
    for (uint32_t i = 0; i < cnt; i++) {                  /* validate, then fill: no partial */
        const uint8_t *rec = buf + 32 + (size_t)i * ORB_GAL_REC_BYTES;
        if (rec[ORB_GAL_NAME_MAX - 1] || !gal_photo_name_ok((const char *)rec)) return false;
        if (rec[72] != 0) return false;
        for (int k = 0; k < ORB_GAL_KEY_HEX; k++) {
            const uint8_t c = rec[60 + k];
            if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false;
        }
        if (rec[73] > GAL_PARKED || rec[74] > GAL_R_WRITE || rec[76] || rec[77] || rec[78] ||
            rec[79]) return false;
    }
    ix->count = cnt;
    ix->generation = rd32(buf + 8);
    ix->walk_cap = rd32(buf + 20);
    ix->cap = cap;
    ix->format = 1;
    memset(ix->albums, 0, sizeof(gal_album_t) * (size_t)ORB_GAL_ALBUM_MAX);
    ix->album_n = 1;
    for (uint32_t i = 0; i < cnt; i++) {
        const uint8_t *rec = buf + 32 + (size_t)i * ORB_GAL_REC_BYTES;
        gal_row_t *r = ix->rows + i;
        memset(r, 0, sizeof *r);
        memcpy(r->name, rec, strlen((const char *)rec));
        r->size = rd32(rec + 56);
        memcpy(r->key, rec + 60, ORB_GAL_KEY_HEX);
        r->status = rec[73];
        r->reason = rec[74];
        r->fails = rec[75];
        r->album = 0;                                    /* the world a v1 index describes */
    }
    return true;
}

/* ---- crops.json (plan §2.5, format 2: design §3) --------------------------------------- */

/* Format 2 carries the name in a member, not in a key: orb_json cuts a key at 31 bytes and a
 * photo name runs to 55, so a crop for a Pixel's 35-byte PXL_…PORTRAIT.jpg was never found
 * under format 1 (design §1). The canonical document, byte for byte:
 *
 *   {"v":2,"crops":[
 *   {"name":"IMG 1.jpg","size":4183552,"cx":0.620000005,"cy":0.409999996,"zoom":2.29999995,"rot":0}
 *   ]}
 *
 * the header, then one row per line, then the tail; the empty file is `{"v":2,"crops":[\n]}\n`.
 * The reader's rules and G1's clamps are §3's; the strict domain under gal_crop_ok is what a
 * route may save, so the writer never saves a number the reader would have to clamp. */
#define CROPS_HDR  "{\"v\":2,\"crops\":[\n"
#define CROPS_TAIL "]}\n"

/* The rows of one document, in file order, through orb_json's tokenizer — one reading for the
 * count, the table and the finder, so the three cannot disagree. Answers the rows it kept, or -1
 * for a document the reader refuses whole: an error anywhere short of its END (a cut file is
 * never a half-table), a root that is not an object, a "v" that is not 2, no "crops", a "crops"
 * that is not an array. `name`, when given, is the only row asked for; `ents`/`cap` may be
 * nothing at all (the count) or one row (the finder). The first row for a name wins, checked
 * before anything is sorted, so the row kept is the first in file order. */
static int crops_walk(const char *buf, size_t len, const char *name,
                      gal_crop_ent_t *ents, int cap)
{
    if (buf == NULL || len == 0) return -1;
    orb_json_t j;
    orb_json_tok_t t;
    orb_json_begin(&j, buf, len);
    int kept = 0, state = 0;                 /* 0 before the root, 1 in it, 2 in crops, 3 past it */
    int have_v = 0, have_crops = 0;
    for (;;) {
        const int32_t r = orb_json_next(&j, &t);
        if (r == ORB_JSON_ERROR) return -1;
        if (r == ORB_JSON_END) return state == 3 && have_v && have_crops ? kept : -1;
        if (state == 0) {
            if (r != ORB_JSON_OBJ || t.depth != 0) return -1;        /* the root is an object */
            state = 1;
            continue;
        }
        if (state == 1 && r == ORB_JSON_OBJ_END) { state = 3; continue; }
        if (state == 1) {                                   /* the root's own members, by key */
            /* A cut key is longer than ORB_JSON_KEY_MAX, so it cannot be "v" and cannot be
             * "crops": it is one more member we do not know, which §3 says to ignore — and a
             * document that carries one is still our rows, still our crops. Refusing it would
             * send every photo on the card back to auto over a member that is none of our
             * business. */
            if (!strcmp(t.key, "v")) {
                if (r != ORB_JSON_NUM || t.num != 2.0) return -1;    /* any other v is no crops */
                have_v = 1;
            } else if (!strcmp(t.key, "crops")) {
                if (r != ORB_JSON_ARR) return -1;                    /* not an array: refused */
                have_crops = 1;
                state = 2;
            } else if (r == ORB_JSON_OBJ || r == ORB_JSON_ARR) {
                if (orb_json_skip(&j) == ORB_JSON_ERROR) return -1;  /* a member we do not know */
            }
            continue;
        }
        if (state == 3) return -1;                     /* what follows a closed root is not ours */
        /* state 2: the crops array, whose elements sit at depth 2. Anything that is not a flat
         * object with the four numbers is skipped, and the rest of the document still counts. */
        if (r == ORB_JSON_ARR_END) { if (t.depth == 1) state = 1; continue; }
        if (r != ORB_JSON_OBJ || t.depth != 2) continue;            /* a row is an object, flat */
        char nm[ORB_GAL_NAME_MAX];
        nm[0] = 0;
        uint32_t size = 0;
        float cx = 0.5f, cy = 0.5f, zoom = 1.0f;
        int rot = 0, have_size = 0, have_cx = 0, have_cy = 0, dead = 0;
        for (;;) {
            const int32_t m = orb_json_next(&j, &t);
            if (m == ORB_JSON_OBJ_END) break;
            if (m == ORB_JSON_ERROR || m == ORB_JSON_END) return -1;
            if (m == ORB_JSON_OBJ || m == ORB_JSON_ARR) {          /* a row is a flat object */
                if (orb_json_skip(&j) == ORB_JSON_ERROR) return -1;
                continue;
            }
            if (!strcmp(t.key, "name")) {
                if (m == ORB_JSON_STR && !t.str_trunc && strlen(t.str) < ORB_GAL_NAME_MAX &&
                        gal_photo_path_ok(t.str) && !nm[0])
                    memcpy(nm, t.str, strlen(t.str) + 1);
                else dead = 1;                    /* cut, refused or not a string: not a row */
                continue;
            }
            if (m != ORB_JSON_NUM) continue;            /* a member of a row that is not a crop */
            /* clamped before the casts: a double out of range is undefined in C */
            if (!strcmp(t.key, "size")) {
                size = t.num >= 0 && t.num < 4294967296.0 ? (uint32_t)t.num : 0;
                have_size = 1;
            }
            else if (!strcmp(t.key, "cx")) { cx = (float)t.num; have_cx = 1; }
            else if (!strcmp(t.key, "cy")) { cy = (float)t.num; have_cy = 1; }
            else if (!strcmp(t.key, "zoom")) zoom = (float)t.num;
            else if (!strcmp(t.key, "rot")) rot = t.num > -1e6 && t.num < 1e6 ? (int)t.num : 0;
        }
        if (dead || !nm[0] || !have_size || !have_cx || !have_cy) continue;
        if (cx < 0.0f) cx = 0.0f; else if (cx > 1.0f) cx = 1.0f;
        if (cy < 0.0f) cy = 0.0f; else if (cy > 1.0f) cy = 1.0f;
        if (!(zoom >= 1.0f)) zoom = 1.0f;                          /* NaN, 0 and a negative say 1 */
        if (zoom > 16.0f) zoom = 16.0f;
        if (name != NULL && strcmp(nm, name) != 0) continue;
        if (ents == NULL) { if (kept < ORB_GAL_MAX_FILES) kept++; continue; }
        if (kept >= cap) continue;                                 /* at most cap, as asked */
        int dup = 0;
        for (int i = 0; i < kept; i++)
            if (!strcmp(ents[i].name, nm)) { dup = 1; break; }
        if (dup) continue;                                  /* §3: the first row for a name wins */
        memcpy(ents[kept].name, nm, strlen(nm) + 1);
        ents[kept].crop.cx = cx;
        ents[kept].crop.cy = cy;
        ents[kept].crop.zoom = zoom;
        ents[kept].crop.rot = ((rot % 4) + 4) % 4;
        ents[kept].crop.size = size;
        ents[kept].crop.auto_crop = false;                        /* an auto crop has no row */
        kept++;
    }
}

/* A parse's row count, to size the one allocation the document needs. Names that repeat are
 * counted twice here: an over-count costs a few bytes of PSRAM, an under-count would lose a row,
 * and the set a first-wins rule needs is more than a pure function may keep on the stack. */
int gal_crops_count(const char *buf, size_t len)
{
    return crops_walk(buf, len, NULL, NULL, 0);
}

/* strcmp is the only order: once the duplicate names are gone no two rows compare equal, so how
 * the sort is done cannot change the answer, and qsort moves nothing that is already in place. */
static int crops_cmp(const void *a, const void *b)
{
    return strcmp(((const gal_crop_ent_t *)a)->name, ((const gal_crop_ent_t *)b)->name);
}

int gal_crops_parse(const char *buf, size_t len, gal_crop_ent_t *ents, int cap)
{
    const int kept = crops_walk(buf, len, NULL, ents, cap > 0 ? cap : 0);
    if (kept < 0) return -1;
    if (kept > 1) qsort(ents, (size_t)kept, sizeof *ents, crops_cmp);
    return kept;
}

/* Where `name` is, or where it belongs in, a sorted table. */
static int crops_pos(const gal_crop_ent_t *ents, int n, const char *name, int *found)
{
    int lo = 0, hi = n;
    while (lo < hi) {
        const int mid = lo + ((hi - lo) >> 1);
        const int c = strcmp(ents[mid].name, name);
        if (c == 0) { *found = 1; return mid; }
        if (c < 0) lo = mid + 1;
        else hi = mid;
    }
    *found = 0;
    return lo;
}

const gal_crop_ent_t *gal_crops_lookup(const gal_crop_ent_t *ents, int n, const char *name)
{
    if (ents == NULL || name == NULL || n <= 0) return NULL;
    int found = 0;
    const int at = crops_pos(ents, n, name, &found);
    return found ? &ents[at] : NULL;
}

/* Plan §2.5's row, by the reader's rules of design §3 — the same reading as the table, so the
 * answer is what gal_crops_parse + gal_crops_lookup + the identity give. `out->size` is the
 * identity the caller carries in, 0 is any size, and a refusal leaves `out` as it was. */
bool gal_crop_json_find(const char *buf, size_t len, const char *name, gal_crop_t *out)
{
    if (buf == NULL || name == NULL || out == NULL) return false;
    gal_crop_ent_t one;
    memset(&one, 0, sizeof one);
    const uint32_t want = out->size;
    if (crops_walk(buf, len, name, &one, 1) != 1) return false;
    if (want && one.crop.size != want) return false;    /* a different file: back to auto */
    *out = one.crop;
    return true;
}

/* The strict domain (design §3): what a route may save, because the writer refuses everything
 * the reader would have to clamp. One comparison each, so a NaN and both infinities fail. */
bool gal_crop_ok(const gal_crop_t *c)
{
    if (c == NULL || c->auto_crop || c->size == 0) return false;
    if (!(c->cx >= 0.0f && c->cx <= 1.0f)) return false;
    if (!(c->cy >= 0.0f && c->cy <= 1.0f)) return false;
    if (!(c->zoom >= 1.0f && c->zoom <= 16.0f)) return false;
    return c->rot >= 0 && c->rot <= 3;
}

/* The one change a route makes to a table, keeping it sorted: the row at the name's place, a
 * new row at the place the search already found, or the rows above a removed one slid down. */
int gal_crops_put(gal_crop_ent_t *ents, int n, int cap, const char *name, const gal_crop_t *crop)
{
    if (ents == NULL || name == NULL || n < 0 || cap < n) return -1;
    if (!gal_photo_path_ok(name)) return -1;
    if (crop != NULL && !gal_crop_ok(crop)) return -1;
    int found = 0;
    const int at = crops_pos(ents, n, name, &found);
    if (!found && crop == NULL) return n;               /* removing a name with no row */
    if (found && crop == NULL) {
        memmove(ents + at, ents + at + 1, (size_t)(n - at - 1) * sizeof *ents);
        memset(&ents[n - 1], 0, sizeof ents[n - 1]);
        return n - 1;
    }
    if (found) {
        ents[at].crop = *crop;                          /* a replace keeps the count */
        return n;
    }
    if (n >= cap) return -1;                            /* no room for one more name */
    memmove(ents + at + 1, ents + at, (size_t)(n - at) * sizeof *ents);
    memset(ents[at].name, 0, sizeof ents[at].name);
    memcpy(ents[at].name, name, strlen(name) + 1);
    ents[at].crop = *crop;
    return n + 1;
}

/* One row's line, into a buffer of ORB_GAL_CROP_ROW_MAX: answers its length, or 0 for a row that
 * does not fit its own line. Names pass gal_photo_name_ok and so hold no '"' or '\\', but the
 * escaping is here anyway: this is the writer's half of a file a hand-editor may yet rewrite. */
static size_t crops_row_emit(const gal_crop_ent_t *e, char *out, size_t cap)
{
    char nm[2 * ORB_GAL_NAME_MAX];
    size_t o = 0;
    for (const char *p = e->name; *p != '\0'; p++) {
        if (*p == '"' || *p == '\\') {
            if (o + 1 >= sizeof nm) return 0;
            nm[o++] = '\\';
        }
        if (o + 1 >= sizeof nm) return 0;
        nm[o++] = *p;
    }
    nm[o] = '\0';
    const int k = snprintf(out, cap,
                           "{\"name\":\"%s\",\"size\":%" PRIu32 ",\"cx\":%.9g,\"cy\":%.9g,"
                           "\"zoom\":%.9g,\"rot\":%d}",
                           nm, e->crop.size, (double)e->crop.cx, (double)e->crop.cy,
                           (double)e->crop.zoom, e->crop.rot);
    return k > 0 && (size_t)k < cap ? (size_t)k : 0;
}

/* The canonical document (design §3): the header, the rows one per line, the tail. Two passes,
 * because a length is only known at the end of the second and the cap is checked before the
 * first byte lands. Nine significant digits round-trip every float, so a crop read back from
 * this is bit-identical to the one that was written — which is what (b)'s header echo compares. */
size_t gal_crops_emit(const gal_crop_ent_t *ents, int n, char *out, size_t cap)
{
    if (out == NULL || n < 0 || (n > 0 && ents == NULL)) return 0;
    char line[ORB_GAL_CROP_ROW_MAX];
    const size_t hdr = sizeof CROPS_HDR - 1, tail = sizeof CROPS_TAIL - 1;
    size_t need = hdr + tail + (n > 0 ? 2u * (size_t)n - 1u : 0u);   /* each row's ",\n", one less */
    for (int i = 0; i < n; i++) {
        const size_t k = crops_row_emit(ents + i, line, sizeof line);
        if (k == 0 || k + 2 > sizeof line) return 0;     /* a row over its own line: refused */
        need += k;
    }
    if (need > cap) return 0;                            /* §3: 0, and nothing promised in out */
    size_t o = 0;
    memcpy(out + o, CROPS_HDR, hdr);
    o += hdr;
    for (int i = 0; i < n; i++) {
        const size_t k = crops_row_emit(ents + i, line, sizeof line);
        memcpy(out + o, line, k);
        o += k;
        if (i + 1 < n) out[o++] = ',';                  /* the rows are joined by ",\n" */
        out[o++] = '\n';
    }
    memcpy(out + o, CROPS_TAIL, tail);
    return o + tail;
}

/* ---- the merge (design §4's five transitions) ----------------------------------------- */

/* The row that speaks for `name`, in index order, skipping rows the merge already dropped: the
 * card's listing is case-sensitive, so two names differing in case are two rows and this never
 * de-duplicates them. */
static int row_by_name(const gal_row_t *rows, uint32_t n, const char *name, const uint8_t *dead)
{
    for (uint32_t i = 0; i < n; i++) {
        if (dead[i / 8] & (uint8_t)(1u << (i % 8))) continue;
        if (!strcmp(rows[i].name, name)) return (int)i;
    }
    return -1;
}

/* The row that carries `key` besides `skip`, or -1: the collision design §4 refuses to hide. */
static int row_by_key(const gal_row_t *rows, uint32_t n, const char *key, int skip,
                      const uint8_t *dead)
{
    for (uint32_t i = 0; i < n; i++) {
        if ((int)i == skip || (dead[i / 8] & (uint8_t)(1u << (i % 8)))) continue;
        if (!strncmp(rows[i].key, key, ORB_GAL_KEY_HEX + 1)) return (int)i;
    }
    return -1;
}

static void row_set(gal_row_t *r, const gal_walk_entry_t *w, uint8_t status, uint8_t reason)
{
    const size_t l = strlen(w->name);
    memcpy(r->name, w->name, l);
    r->name[l] = 0;
    r->size = w->size;
    memcpy(r->key, w->key, ORB_GAL_KEY_HEX + 1);
    r->status = status;
    r->reason = reason;
    r->fails = 0;
    r->album = w->album;                              /* gal7-2: the folder that owns it */
}

static void prune_add(gal_prune_t *pr, const char *key)
{
    /* Bounded twice: by the caller's array and by the index's own ceiling (§4). */
    if (!pr || !pr->keys || pr->count >= pr->cap || pr->count >= ORB_GAL_MAX_FILES) return;
    for (uint32_t i = 0; i < pr->count; i++)                 /* one key is pruned once */
        if (!strncmp(pr->keys[i], key, ORB_GAL_KEY_HEX + 1)) return;
    memcpy(pr->keys[pr->count], key, ORB_GAL_KEY_HEX + 1);
    pr->count++;
}

/* Design §4's five transitions, in walk order and deterministic: (1) a name the index never saw
 * becomes a PENDING row; (2) a row whose key stands keeps its status, so PENDING, FAILED, UNSUP
 * and PARKED all persist and an UNSUP file is never re-opened at the same size; (3) a replaced
 * file resets to PENDING and its old key is pruned; a name the walk did not list is gone and its
 * key with it; and two live names with one key — the collision that must not be silent — cost the
 * row the walk reached earlier its READY and queue the survivor to re-render, since one key holds
 * exactly one render. Both rows stay. True answers "the merge moved something", which is what
 * tells the pass to rewrite index.bin.
 *
 * gal7-2 adds the album dimension without a sixth transition: the walk's own album table is
 * adopted wholesale when the walk carries one — the table is what the folders on the card
 * say, not something history can hold — and a row that keeps its key picks up the album the
 * walk says owns it; it counts as moved because index.bin itself changed. gal8-3: a row's name
 * is its display path (`<folder>/<name>`), so a file a computer moves between folders is a new
 * name here and renders again; the page's own moves carry the cache to the new key first
 * (orb_photo_http.c's album routes) and leave nothing for this merge to do. */
bool gal_merge(gal_index_t *ix, const gal_walk_t *walk, gal_prune_t *prune)
{
    if (!ix || !ix->rows || ix->count > ix->cap || ix->count > ORB_GAL_MAX_FILES) return false;
    if (walk && walk->albums && ix->albums == NULL) return false;  /* nowhere to adopt it */
    uint8_t lived[(ORB_GAL_MAX_FILES + 7) / 8];   /* rows a walk entry claimed, by index */
    uint8_t dead[(ORB_GAL_MAX_FILES + 7) / 8];    /* rows the merge dropped */
    memset(lived, 0, sizeof lived);
    memset(dead, 0, sizeof dead);
    bool moved = false;
    uint32_t n = ix->count;                       /* rows in the array, dropped ones included */

    /* Adopt the walk's album table whole or not at all. An entry naming a slot the adopted
     * table does not hold is one more listing this merge refuses to carry. */
    if (walk && walk->albums && walk->album_n >= 1 && walk->album_n <= ORB_GAL_ALBUM_MAX &&
        albums_table_ok(walk->albums, walk->album_n) &&
        (ix->album_n != walk->album_n ||
         memcmp(ix->albums, walk->albums,
                sizeof(gal_album_t) * (size_t)walk->album_n) != 0)) {
        memcpy(ix->albums, walk->albums, sizeof(gal_album_t) * (size_t)walk->album_n);
        ix->album_n = walk->album_n;
        moved = true;
    }

    for (uint32_t i = 0; walk && i < walk->count; i++) {
        const gal_walk_entry_t *w = walk->items + i;
        const size_t nl = strlen(w->name);
        if (nl == 0 || nl >= ORB_GAL_NAME_MAX || !gal_photo_path_ok(w->name)) continue;
        if (walk->albums && w->album >= ix->album_n) continue;  /* an album this table lacks */
        int at = row_by_name(ix->rows, n, w->name, dead);
        if (at < 0) {                                           /* (1) a name, newly listed */
            if (n >= ix->cap || n >= ORB_GAL_MAX_FILES) continue;  /* §8's cap: the rest wait */
            row_set(ix->rows + n, w, GAL_PENDING, GAL_R_NONE);
            at = (int)n++;
            moved = true;
        }
        gal_row_t *r = ix->rows + at;
        if (strncmp(r->key, w->key, ORB_GAL_KEY_HEX + 1) != 0 || r->size != w->size) {
            prune_add(prune, r->key);                             /* (3) replaced */
            row_set(r, w, GAL_PENDING, GAL_R_NONE);
            moved = true;
        } else if (walk->albums && r->album != w->album) {
            r->album = w->album;          /* the file moved folders; the render stands */
            moved = true;
        }
        const int other = row_by_key(ix->rows, n, r->key, at, dead);
        if (other >= 0 && (lived[other / 8] & (uint8_t)(1u << (other % 8)))) {
            /* The row the walk reached first loses its READY — it cannot own the render the
             * other name already holds — and the survivor is queued to re-render it. Both rows
             * stay: a live file keeps its row, and its fails counter is what eventually parks
             * the pair. The loser's key is NOT pruned: it is the survivor's own file. */
            const int due = r->status == GAL_PENDING || r->status == GAL_READY;
            if (ix->rows[other].status == GAL_READY) {
                ix->rows[other].status = GAL_PENDING;
                ix->rows[other].reason = GAL_R_NONE;
                moved = true;
            }
            if (r->status == GAL_READY) {
                r->status = GAL_PENDING;
                r->reason = GAL_R_NONE;
            }
            if (due) {                                          /* a row already in trouble stays */
                if (prune) prune->requeue++;                    /* as it is: the pass parks it,   */
                moved = true;                                   /* the merge does not re-open it  */
            }
        }
        lived[at / 8] |= (uint8_t)(1u << (at % 8));
    }

    /* (4) gone: every row no live name claimed dies, and its key with it. */
    for (uint32_t i = 0; i < n; i++) {
        if (lived[i / 8] & (uint8_t)(1u << (i % 8))) continue;
        if (!(dead[i / 8] & (uint8_t)(1u << (i % 8)))) {
            prune_add(prune, ix->rows[i].key);
            dead[i / 8] |= (uint8_t)(1u << (i % 8));
        }
        moved = true;
    }

    ix->count = n;
    uint32_t keep = 0;                                   /* compact: the living keep their order */
    for (uint32_t i = 0; i < n; i++)
        if (!(dead[i / 8] & (uint8_t)(1u << (i % 8)))) ix->rows[keep++] = ix->rows[i];
    if (keep != n) moved = true;
    ix->count = keep;
    if (moved) ix->generation++;                        /* G2's seed moves with the index */
    return moved;
}


/* ---- gal8-3: the album routes' edits, the walk's own end state ---------------------------
 * A route that moved files on the card leaves the served index exactly where the next walk would:
 * the album table holds the folders, sorted, root first; a row's name is its display path and its
 * key that path's; every row's album byte names its folder's slot. The edit is made in place —
 * a row that moved keeps its status (its cache came with it), its fails and its place in the walk
 * order — and `map` answers where each old slot went (0xFF: gone), so the caller can carry the
 * one selection that names a slot. The table is never left half-edited: every refusal is decided
 * before the first byte moves. */

/* the slot of `name` in the table, exact bytes (the card's own spelling), or -1 */
static int alb_slot(const gal_index_t *ix, const char *name)
{
    for (uint32_t i = 1; i < ix->album_n; i++)
        if (!strcmp(ix->albums[i].name, name)) return (int)i;
    return -1;
}

/* the row whose display path is `path`, or -1 */
static int edit_row(const gal_index_t *ix, const char *path)
{
    for (uint32_t i = 0; i < ix->count; i++)
        if (!strcmp(ix->rows[i].name, path)) return (int)i;
    return -1;
}

/* the album part of a display path ("" for a root photo) into out */
static void path_album(const char *path, char out[ORB_GAL_NAME_MAX])
{
    const char *s = strchr(path, '/');
    const size_t l = s ? (size_t)(s - path) : 0;
    memcpy(out, path, l);
    out[l] = '\0';
}

/* gal8: the album slot a display path belongs to, for a row made outside the walk (an upload's
 * request, before the pass that walks it): 0 for a root photo, the folder's slot when the table
 * holds it, else album_n — outside every album, so it is counted nowhere until the walk files
 * it, rather than shown under whatever album a reused record last held. */
uint8_t gal_path_album_slot(const gal_index_t *ix, const char *path)
{
    if (ix == NULL || path == NULL || strchr(path, '/') == NULL) return 0;
    char alb[ORB_GAL_NAME_MAX];
    path_album(path, alb);
    const int slot = alb_slot(ix, alb);
    return (uint8_t)(slot > 0 ? slot : (int)ix->album_n);
}

/* the table with `drop` taken out and `add` put in, sorted; map[old] = new slot or 0xFF */
static void alb_resort(gal_index_t *ix, int drop, const char *add, uint8_t map[ORB_GAL_ALBUM_MAX])
{
    gal_album_t was[ORB_GAL_ALBUM_MAX];
    const uint32_t n = ix->album_n;
    memcpy(was, ix->albums, sizeof(gal_album_t) * n);
    uint32_t m = 1;
    bool placed = (add == NULL);
    for (uint32_t i = 0; i < ORB_GAL_ALBUM_MAX; i++) map[i] = (i < n) ? (uint8_t)i : 0xFF;
    memset(ix->albums + 1, 0, sizeof(gal_album_t) * (ORB_GAL_ALBUM_MAX - 1));
    for (uint32_t i = 1; i < n; i++) {
        if ((int)i == drop) { map[i] = 0xFF; continue; }
        if (!placed && strcmp(add, was[i].name) < 0) {
            snprintf(ix->albums[m].name, ORB_GAL_NAME_MAX, "%s", add);
            m++;
            placed = true;
        }
        ix->albums[m] = was[i];
        map[i] = (uint8_t)m++;
    }
    if (!placed) snprintf(ix->albums[m++].name, ORB_GAL_NAME_MAX, "%s", add);
    ix->album_n = m;
}

int gal_index_edit(gal_index_t *ix, int op, const char *a, const char *b,
                   uint8_t map[ORB_GAL_ALBUM_MAX])
{
    uint8_t own[ORB_GAL_ALBUM_MAX];
    if (map == NULL) map = own;
    for (uint32_t i = 0; i < ORB_GAL_ALBUM_MAX; i++) map[i] = (uint8_t)i;
    if (!ix || !ix->rows || !ix->albums || ix->album_n < 1 || ix->album_n > ORB_GAL_ALBUM_MAX ||
        ix->count > ix->cap || a == NULL)
        return GAL_EDIT_BAD;

    if (op == GAL_EDIT_ALBUM_ADD || op == GAL_EDIT_ALBUM_RENAME || op == GAL_EDIT_ALBUM_DROP) {
        const char *to = (op == GAL_EDIT_ALBUM_ADD) ? a : b;
        if (!gal_photo_name_ok(a)) return GAL_EDIT_BAD;                   /* never the root */
        if (op != GAL_EDIT_ALBUM_DROP && (to == NULL || !gal_photo_name_ok(to))) return GAL_EDIT_BAD;
        const int from = (op == GAL_EDIT_ALBUM_ADD) ? -1 : alb_slot(ix, a);
        if (op != GAL_EDIT_ALBUM_ADD && from < 0) return GAL_EDIT_MISSING;
        if (op != GAL_EDIT_ALBUM_DROP && alb_slot(ix, to) >= 0) return GAL_EDIT_EXISTS;
        if (op == GAL_EDIT_ALBUM_ADD && ix->album_n >= ORB_GAL_ALBUM_MAX) return GAL_EDIT_FULL;
        if (op == GAL_EDIT_ALBUM_RENAME)                     /* every path must fit, first */
            for (uint32_t i = 0; i < ix->count; i++) {
                if (ix->rows[i].album != (uint8_t)from) continue;
                char np[ORB_GAL_NAME_MAX];
                const char *leaf = strchr(ix->rows[i].name, '/');
                if (!gal_photo_path(to, leaf ? leaf + 1 : ix->rows[i].name, np))
                    return GAL_EDIT_LONG;
            }
        alb_resort(ix, from, op == GAL_EDIT_ALBUM_DROP ? NULL : to, map);
        if (op == GAL_EDIT_ALBUM_RENAME) map[from] = (uint8_t)alb_slot(ix, to);  /* its rows follow */
        uint32_t keep = 0;
        for (uint32_t i = 0; i < ix->count; i++) {
            gal_row_t *r = ix->rows + i;
            const bool mine = (int)r->album == from;
            if (mine && op == GAL_EDIT_ALBUM_DROP) continue;   /* the folder went: so do its rows */
            if (mine) {
                char np[ORB_GAL_NAME_MAX];
                const char *leaf = strchr(r->name, '/');
                gal_photo_path(to, leaf ? leaf + 1 : r->name, np);
                memset(r->name, 0, sizeof r->name);
                memcpy(r->name, np, strlen(np));
                gal_key(r->name, r->size, r->key);
            }
            r->album = map[r->album] == 0xFF ? 0 : map[r->album];
            ix->rows[keep++] = *r;
        }
        ix->count = keep;
        ix->generation++;
        return GAL_EDIT_OK;
    }

    if (op != GAL_EDIT_MOVE && op != GAL_EDIT_COPY && op != GAL_EDIT_COPY_BARE)
        return GAL_EDIT_BAD;
    if (b == NULL || !gal_photo_path_ok(a) || !gal_photo_path_ok(b)) return GAL_EDIT_BAD;
    const int at = edit_row(ix, a);
    if (at < 0) return GAL_EDIT_MISSING;
    if (edit_row(ix, b) >= 0) return GAL_EDIT_EXISTS;
    char alb[ORB_GAL_NAME_MAX];
    path_album(b, alb);
    const int slot = alb[0] ? alb_slot(ix, alb) : 0;
    if (slot < 0) return GAL_EDIT_MISSING;
    if (op != GAL_EDIT_MOVE && (ix->count >= ix->cap || ix->count >= ORB_GAL_MAX_FILES))
        return GAL_EDIT_FULL;
    gal_row_t *r = (op == GAL_EDIT_MOVE) ? ix->rows + at : ix->rows + ix->count;
    if (op != GAL_EDIT_MOVE) {
        *r = ix->rows[at];
        ix->count++;
    }
    memset(r->name, 0, sizeof r->name);
    memcpy(r->name, b, strlen(b));
    gal_key(r->name, r->size, r->key);
    r->album = (uint8_t)slot;
    if (op == GAL_EDIT_COPY_BARE) {           /* its cache did not come: the pass converts it */
        r->status = GAL_PENDING;
        r->reason = GAL_R_NONE;
        r->fails = 0;
    }
    ix->generation++;
    return GAL_EDIT_OK;
}

/* the crops rows the same edits carry: a photo's row goes with it (move), is cloned (copy), or
 * every row of an album goes under the new folder (album rename). *moved counts the rows that
 * went; nothing matched answers n with *moved 0 and the table untouched. */
int gal_crops_carry(gal_crop_ent_t *ents, int n, int cap, int op, const char *a, const char *b,
                    int *moved)
{
    if (moved) *moved = 0;
    if (ents == NULL || a == NULL || b == NULL || n < 0 || cap < n) return -1;
    if (op == GAL_EDIT_MOVE || op == GAL_EDIT_COPY) {
        if (!gal_photo_path_ok(a) || !gal_photo_path_ok(b)) return -1;
        const gal_crop_ent_t *e = gal_crops_lookup(ents, n, a);
        if (e == NULL) return n;
        const gal_crop_t c = e->crop;
        int n2 = gal_crops_put(ents, n, cap, b, &c);
        if (n2 < 0) return -1;
        if (op == GAL_EDIT_MOVE) n2 = gal_crops_put(ents, n2, cap, a, NULL);
        if (moved) *moved = 1;
        return n2;
    }
    if (op != GAL_EDIT_ALBUM_RENAME || !gal_photo_name_ok(a) || !gal_photo_name_ok(b)) return -1;
    const size_t al = strlen(a);
    int went = 0;
    for (int pass = 0; pass < n; pass++) {          /* one row per turn: puts re-sort the table */
        int hit = -1;
        for (int i = 0; i < n; i++)
            if (!strncmp(ents[i].name, a, al) && ents[i].name[al] == '/') { hit = i; break; }
        if (hit < 0) break;
        char np[ORB_GAL_NAME_MAX], old[ORB_GAL_NAME_MAX];
        snprintf(old, sizeof old, "%s", ents[hit].name);
        const gal_crop_t c = ents[hit].crop;
        n = gal_crops_put(ents, n, cap, old, NULL);
        if (gal_photo_path(b, old + al + 1, np)) n = gal_crops_put(ents, n, cap, np, &c);
        if (n < 0) return -1;                        /* a removal made room: cannot happen */
        went++;
    }
    if (moved) *moved = went;
    return n;
}

/* ---- the band (plan §2.2 step 4, design §5.4) ----------------------------------------- */

/* Design §5.4(ii)'s map, table-driven: the eight EXIF symmetries as (swap, flip x, flip y), the
 * four quarter-turns the same form, and the answer the composed one gives. Rows and columns are
 * plane indices inside the m x m square. False when the pair is not a pair: the caller's
 * orientation came from gal_exif_orient and is 1..8 by construction. */
static void gal_sym(const uint8_t *t, int m, int px, int py, int *ox, int *oy)
{
    const int vx = t[0] ? py : px, vy = t[0] ? px : py;
    *ox = t[1] ? (m - 1 - vx) : vx;
    *oy = t[2] ? (m - 1 - vy) : vy;
}

/* The bench's jb_put generalised (§5.4(ii)): the crop's dest pixel through the EXIF orientation
 * and the editor's quarter-turns into the plane. Both symmetries are self-inverse or transpose
 * forms of the square, so the composition is one more of the eight. */
bool gal_orient_map(int orient, int rot, int m, int dx, int dy, int *x, int *y)
{
    if (!x || !y || m <= 0) return false;
    if (orient < 1 || orient > 8) return false;
    if (dx < 0 || dy < 0 || dx >= m || dy >= m) return false;
    const uint8_t *e = GAL_E[orient - 1], *r = GAL_R[((rot % 4) + 4) % 4];
    int ux, uy;
    gal_sym(e, m, dx, dy, &ux, &uy);                 /* the upright image */
    gal_sym(r, m, ux, uy, x, y);                     /* and the editor's turn on it */
    return true;
}

/* Design §5.4(i): the band on a rect instead of the centre square. The rect is the caller's
 * gal_crop_rect answer at 1/1, shifted by the scale it will decode at; the plane and the sums
 * belong to the caller, and the plane arrives zeroed. */
void gal_band_init(gal_band *b, int orient, int rot, const gal_rect_t *r, int scale,
                   uint16_t plane[ORB_GAL_SIDE * ORB_GAL_SIDE])
{
    if (!b || !r) return;
    const int s = (scale < 0 || scale > 3) ? 0 : scale;
    if (!(orient >= 1 && orient <= 8)) orient = 1;
    b->plane = plane;
    b->sx0 = r->x >> s;
    b->sy0 = r->y >> s;
    b->side = (r->w >> s) > 0 ? (r->w >> s) : 1;
    b->orient = orient;
    b->rot = ((rot % 4) + 4) % 4;
    b->next_row = 0;
}

/* Design §5.4(i): the band's flush, lifted from the bench's jb_flush. Every dest row whose
 * source rows are all behind `upto` is whole: average its columns, pack the RGB565 pixel the
 * panel wants, and hand the slot to whatever row wraps around to it. */
void gal_band_flush(gal_band *b, int upto)
{
    if (!b || !b->acc || !b->plane || b->side <= 0) return;
    while (b->next_row < ORB_GAL_SIDE) {
        const int d = b->next_row;
        const int src_end = (int)(((int64_t)(d + 1) * b->side + ORB_GAL_SIDE - 1) / ORB_GAL_SIDE);
        if (src_end > upto) break;
        uint16_t (*a)[4] = b->acc + (d % ORB_GAL_BAND_ROWS) * ORB_GAL_SIDE;
        for (int x = 0; x < ORB_GAL_SIDE; x++) {
            const unsigned c = a[x][3] ? a[x][3] : 1;
            const unsigned r = a[x][0] / c, g = a[x][1] / c, bl = a[x][2] / c;
            int px, py;
            if (gal_orient_map(b->orient, b->rot, ORB_GAL_SIDE, x, d, &px, &py))
                b->plane[py * ORB_GAL_SIDE + px] =
                    (uint16_t)(((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (bl >> 3));
            a[x][0] = a[x][1] = a[x][2] = a[x][3] = 0;
        }
        b->next_row++;
    }
}

/* Plan §2.2 step 4, the bench's jb_out with int edges and no yields (the engine yields around
 * this): flush what the block passed, box every pixel that falls in the crop into the band, and
 * leave the rest. A block wholly outside accumulates nothing and writes nothing. */
int gal_band_put(gal_band *b, const uint8_t *rgb888, int x0, int y0, int x1, int y1)
{
    if (!b || !b->acc || !b->plane || !rgb888 || x1 < x0 || y1 < y0 || b->side <= 0) return 0;
    const int w = x1 - x0 + 1;
    gal_band_flush(b, y0 - b->sy0);                  /* rows above this block are done */
    const uint8_t *s = rgb888;
    for (int y = y0; y <= y1; y++) {
        const int sy = y - b->sy0;
        if (sy < 0 || sy >= b->side) { s += (size_t)w * 3; continue; }
        const int dy = (int)((int64_t)sy * ORB_GAL_SIDE / b->side);
        if (dy - b->next_row >= ORB_GAL_BAND_ROWS) { s += (size_t)w * 3; continue; }
        uint16_t (*a)[4] = b->acc + (dy % ORB_GAL_BAND_ROWS) * ORB_GAL_SIDE;
        for (int x = x0; x <= x1; x++, s += 3) {
            const int sx = x - b->sx0;
            if (sx < 0 || sx >= b->side) continue;
            uint16_t *q = a[(int)((int64_t)sx * ORB_GAL_SIDE / b->side)];
            if (q[3] >= 1023) continue;              /* §7's 89 KB band is what it is: saturate */
            q[0] += s[0];
            q[1] += s[1];
            q[2] += s[2];
            q[3]++;
        }
    }
    return 1;
}

/* Design §5.4(iii): the square plane into the disc, in place and forward. Row y's span starts at
 * y * 466 in the square and at the cursor in the disc, and the cursor never passes its source:
 * the disc keeps at most 466 pixels a row, so after y rows the cursor sits at or before y * 466,
 * which is exactly where row y's unread pixels begin. No second buffer, and the suite checks the
 * bytes against a from-scratch pack. */
size_t gal_disc_cut(uint16_t plane[ORB_GAL_SIDE * ORB_GAL_SIDE])
{
    if (!plane) return 0;
    size_t at = 0;
    for (uint32_t y = 0; y < ORB_DISC_SIDE; y++) {
        uint32_t x0, x1;
        orb_disc_span(y, &x0, &x1);
        const uint32_t n = x1 - x0 + 1u;
        uint16_t *dst = plane + at;
        const uint16_t *src = plane + (size_t)y * ORB_DISC_SIDE + x0;
        if (dst != src) memmove(dst, src, n * sizeof *plane);
        at += n;
    }
    return at * sizeof *plane;
}

/* gal2 §4 item 3, the one spelling: a served .disc is the header plus the payload and
 * nothing else. A USB host can truncate or pad this file, and the read that follows
 * bounds itself by it — so the boundary is this equality, host-pinned, not a range. */
bool gal_disc_fits(uint64_t size)
{
    return size == (uint64_t)ORB_GAL_HDR_BYTES + ORB_GAL_PAYLOAD;
}

/* ---- the quick look (gal6 §2) --------------------------------------------------------- */

/* The .peek's fits, the same one-spelling rule at the peek's size: the file is the header
 * plus 42,977 pixels and nothing else, so a truncation, a pad or a plate written into this
 * name is refused by the probe before its bytes reach the plane. */
bool gal_peek_fits(uint64_t size)
{
    return size == (uint64_t)ORB_GAL_HDR_BYTES + GAL_PEEK_PAYLOAD;
}

/* Each peek pixel is the 2x2 box of the plane averaged per channel — the peek stands to the
 * plate the way the plate's own row stands to two of the peek's, so the doubling that puts
 * it back on the glass is honest. Rounding by +2 >> 2, not a truncating shift: an average of
 * four 5-bit reds truncated would darken every mid tone. The channel split is RGB565's, the
 * same one gal_prev_strip_fit does one layer up in RGB888. */
bool gal_peek_box_down(const uint16_t *plane, uint16_t *out, uint32_t out_cap_px)
{
    if (!plane || !out) return false;
    if (out_cap_px < GAL_PEEK_SQUARE) return false;
    for (uint32_t y = 0; y < GAL_PEEK_SIDE; y++) {
        const uint16_t *r0 = plane + (size_t)(2u * y) * ORB_GAL_SIDE;
        const uint16_t *r1 = r0 + ORB_GAL_SIDE;
        uint16_t *o = out + (size_t)y * GAL_PEEK_SIDE;
        for (uint32_t x = 0; x < GAL_PEEK_SIDE; x++) {
            const uint16_t *q0 = r0 + 2u * x, *q1 = r1 + 2u * x;
            const uint32_t r = ((((uint32_t)q0[0] >> 11) & 0x1Fu) + (((uint32_t)q0[1] >> 11) & 0x1Fu) +
                                (((uint32_t)q1[0] >> 11) & 0x1Fu) + (((uint32_t)q1[1] >> 11) & 0x1Fu) + 2u) >> 2;
            const uint32_t g = ((((uint32_t)q0[0] >> 5) & 0x3Fu) + (((uint32_t)q0[1] >> 5) & 0x3Fu) +
                                (((uint32_t)q1[0] >> 5) & 0x3Fu) + (((uint32_t)q1[1] >> 5) & 0x3Fu) + 2u) >> 2;
            const uint32_t b = ((((uint32_t)q0[0] & 0x1Fu)) + ((uint32_t)q0[1] & 0x1Fu) +
                                ((uint32_t)q1[0] & 0x1Fu) + ((uint32_t)q1[1] & 0x1Fu) + 2u) >> 2;
            o[x] = (uint16_t)((r << 11) | (g << 5) | b);
        }
    }
    return true;
}

/* The peek's square into its disc, forward and in place — the same walk gal_disc_cut takes,
 * at 233. The cursor stays behind the read head for an ODD side with a stronger margin than
 * for the even one: a row keeps at most 233 px and rows step 466 apart in the source, so the
 * cursor is at or before the middle of the source row it is about to read. */
size_t gal_peek_cut(uint16_t *sq)
{
    if (!sq) return 0;
    size_t at = 0;
    for (uint32_t y = 0; y < GAL_PEEK_SIDE; y++) {
        uint32_t x0, x1;
        orb_disc_span_n(GAL_PEEK_SIDE, y, &x0, &x1);
        const uint32_t n = x1 - x0 + 1u;
        uint16_t *dst = sq + at;
        const uint16_t *src = sq + (size_t)y * GAL_PEEK_SIDE + x0;
        if (dst != src) memmove(dst, src, n * sizeof *sq);
        at += n;
    }
    if (at != GAL_PEEK_PAYLOAD / 2u) return 0;
    return at * sizeof *sq;
}

/* The peek's square at the head of `sq` into the panel's square where it lies: each peek px
 * fills its 2x2 box, so a quick look reads on the glass as a soft 466 plate rather than a
 * small picture in the middle. Rows bottom-up, and each row right-to-left: for y >= 1 the
 * destination row starts past its source row's end (2y >= y/2 + 1), and the last row pair
 * sits at 4*side^2 - 4*side, past the source rows still unread below side^2 - side/2. */
void gal_peek_double(uint16_t *sq, uint32_t small)
{
    if (!sq || !small) return;
    for (uint32_t y = small; y-- > 0;) {
        uint16_t *d0 = sq + (size_t)(2u * y) * (2u * small);
        uint16_t *d1 = d0 + 2u * small;
        const uint16_t *s = sq + (size_t)y * small;
        for (uint32_t x = small; x-- > 0;) {
            d0[2u * x + 1u] = s[x];
            d0[2u * x] = s[x];
            d1[2u * x + 1u] = s[x];
            d1[2u * x] = s[x];
        }
    }
}

/* gal2 §3/§4 (owner Q1: the app numbers READY rows), so READY-ness is filtered here and
 * the walk order is rows in hand — the index's own order is the numbering the imports speak.
 * A NULL row array is an empty index, not a crash: total reads 0 and the answer is -1.
 * gal7-2's `album` narrows the count to one album: -1 every READY row as before, 0.. a
 * READY row only when the index's table holds that album and the row's byte names it. */
int32_t gal_ready_nth(const gal_row_t *rows, uint32_t count, int32_t i, int32_t album,
                      const gal_album_t *albums, uint32_t album_n, int32_t *total)
{
    int32_t found = -1, nth = 0;
    const int sel = (album >= 0 && albums != NULL && album_n >= 1 &&
                     (uint32_t)album < album_n && (uint32_t)album < ORB_GAL_ALBUM_MAX);
    for (uint32_t r = 0; rows != NULL && r < count; r++) {
        if (rows[r].status != GAL_READY) continue;
        if (album >= 0 && (!sel || rows[r].album != (uint8_t)album)) continue;
        if (found < 0 && nth == i) found = (int32_t)r;
        nth++;
        if (total == NULL && found >= 0) break;    /* the row is all that was asked for */
    }
    if (total) *total = nth;
    return found;
}
