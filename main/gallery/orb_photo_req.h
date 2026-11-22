/* orb_photo_req.h — what the gallery's routes are given, and what they make of it
 * (gal3-design §5). Pure C, no IDF include: the same bytes arrive on the host as on the card,
 * and tools/host_photo_http_test.py compiles this .c verbatim so every hostile query, body and
 * header the design §8 lists is decided here, before a handler (gal3-4/-5) touches the card.
 *
 * Two rules from the plan bind everything below (docs/gallery-plan.md §0.3 ruling 20):
 * a value is percent-decoded EXACTLY ONCE, and the decode does not judge anything — a decoded
 * '/' is left in the string for the name rule to refuse, because the v1 page learned the hard
 * way that a fake which decodes %2C and a device that does not are two different programs.
 */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "orb_photo_fmt.h"    /* gal_row_t, gal_crop_t, gal_crop_ent_t, ORB_GAL_NAME_MAX */

#ifdef __cplusplus
extern "C" {
#endif

/* the raw (still encoded) value of `key` in a query string: 1 found (copied, NUL-ended),
 * 0 absent, -1 the key appears twice or more, the value does not fit cap - 1, or an argument is
 * NULL. Keys match whole ("name" never matches "xname=" or "name2="); "key" with no '=' is a
 * present empty value; '&' separates; nothing is decoded. */
int gal_q_raw(const char *query, const char *key, char *out, size_t cap);

/* percent-decode exactly once: "%XX" (hex, either case) is that byte; any other '%' (a short
 * escape, a non-hex digit) is false; a decoded 0x00 is false; '+' stays '+'; false when the
 * output does not fit cap (NUL included). "%252F" decodes to the three bytes "%2F", never '/'. */
bool gal_pct_decode(const char *in, char *out, size_t cap);

typedef enum { GAL_Q_OK = 0, GAL_Q_MISSING, GAL_Q_TWICE, GAL_Q_BAD_ESCAPE, GAL_Q_BAD_NAME } gal_qerr_t;

/* name=: present once, decoded once, judged by gal_photo_name_ok. An empty value, or a raw value
 * longer than 3 * 55 bytes, is GAL_Q_BAD_NAME. out is written only on GAL_Q_OK. */
gal_qerr_t gal_q_name(const char *query, char out[ORB_GAL_NAME_MAX]);

/* a name an upload may create: gal_photo_path_ok (a bare name for the root album, or
 * `<album>/<name>` — gal8, owner 2026-11-20: uploads go straight into an album), ends ".jpg" or
 * ".jpeg" (any case), and holds no ".tmp" anywhere (any case) — the worker's walk would never
 * show it. The route then asks the card for the album: it must already stand. */
bool gal_upload_name_ok(const char *name);

typedef enum { GAL_PART_NONE = -1, GAL_PART_ORIG = 0, GAL_PART_PREVIEW = 1, GAL_PART_CROP = 2 } gal_part_t;

/* part=: present once, decoded once, exactly "orig", "preview" or "crop" (case-sensitive) */
gal_part_t gal_q_part(const char *query);

/* the byte cap of a part: orig 16 MiB, preview 512 KiB, crop 256 KiB; 0 for GAL_PART_NONE */
uint32_t gal_part_cap(gal_part_t p);

typedef enum { GAL_BODY_OK = 0, GAL_BODY_CHUNKED, GAL_BODY_NO_LENGTH, GAL_BODY_TOO_LARGE } gal_body_t;

/* before a byte is read: any Transfer-Encoding header is CHUNKED (whatever Content-Length says);
 * content_len 0 is NO_LENGTH; over cap is TOO_LARGE */
gal_body_t gal_body_gate(size_t content_len, bool has_transfer_encoding, size_t cap);

/* a JPEG starts FF D8 FF: false for fewer than 3 bytes */
bool gal_jpeg_head_ok(const uint8_t *p, size_t n);

#define GAL_CROP_BODY_MAX 256

typedef enum { GAL_CB_OK = 0, GAL_CB_AUTO, GAL_CB_BAD_JSON, GAL_CB_NOT_OBJECT, GAL_CB_UNKNOWN,
               GAL_CB_DUPLICATE, GAL_CB_MISSING, GAL_CB_BAD_VALUE } gal_cb_t;

/* the crop POST's body (§6): strict. On OK/AUTO, out is filled (AUTO: out->size only, auto_crop
 * true); on any refusal *field names the member at fault ("" when none). */
gal_cb_t gal_crop_body(const char *buf, size_t len, gal_crop_t *out, const char **field);

/* gal8-3: the album routes' bodies — {"name"}, {"from","to"}, {"name","from","to"} — every
 * member a JSON string of at most 55 bytes. `want` is the members the route takes, a mask of
 * 1 << GAL_AB_*; every one of them must stand, and no other may. out is zeroed first and holds
 * the strings verbatim (judging them is the route's); a string longer than a name can be lands
 * as "/", which no name rule passes, so it is refused as a name and never cut into one. */
#define GAL_ALBUM_BODY_MAX 512
enum { GAL_AB_NAME = 0, GAL_AB_FROM, GAL_AB_TO, GAL_AB_N };
typedef enum { GAL_AB_OK = 0, GAL_AB_BAD_JSON, GAL_AB_NOT_OBJECT, GAL_AB_UNKNOWN,
               GAL_AB_DUPLICATE, GAL_AB_BAD_VALUE, GAL_AB_MISSING } gal_ab_t;
typedef struct {
    unsigned seen;
    char name[ORB_GAL_NAME_MAX], from[ORB_GAL_NAME_MAX], to[ORB_GAL_NAME_MAX];
} gal_album_body_t;
gal_ab_t gal_album_body(const char *buf, size_t len, unsigned want, gal_album_body_t *out);

/* JSON string escape of s into out (no quotes added): '"' and '\\' escaped, \n \r \t as escapes,
 * other bytes below 0x20 as \u00XX; answers the length, or 0 when it does not fit (an empty s
 * answers 0 too and writes ""). */
size_t gal_json_esc(const char *s, char *out, size_t cap);

/* the list's words for index.bin's columns (gal_status_t, gal_reason_t); "?" past the enum */
const char *gal_status_word(uint8_t status);   /* pending ready unsupported failed parked */
const char *gal_reason_word(uint8_t reason);   /* "" not_jpeg progressive unsupported_jpeg
                                                  too_small read trunc write */

/* one element of the list's "photos" array (§6), with a leading ',' unless first; crop NULL or
 * a size that is not the row's prints "crop":null. Answers the length, 0 when cap is short. */
size_t gal_list_row(const gal_row_t *row, const gal_crop_ent_t *crop, bool first, char *out, size_t cap);

#ifdef __cplusplus
}
#endif
