/* orb_photo_req.c — the gallery's route parsing (contract: orb_photo_req.h, gal3-design §5).
 *
 * Pure C with no platform include, the pattern of orb_photo_fmt.c: tools/host_photo_http_test.py
 * compiles this file verbatim beside the shipped orb_photo_fmt.c and orb_json.c, and every hostile
 * query, header and body the design §8 lists is decided here, on the host, before a handler of
 * gal3-4/-5 lets it near the card.
 *
 * The decode is ours rather than the server's because the two disagree: the query reader this
 * replaces decodes nothing at all (the v1 page's `?names=a,b` arrived with a literal %2C and was
 * read as one unknown name), and a decoder that is generous while a check runs on a different
 * string than the one it inspected is how "%2e%2e%2f" becomes a traversal. So: decode exactly once
 * (plan ruling 20), refuse a bad escape outright, refuse a decoded NUL, leave a decoded '/' in the
 * string for the name rule to refuse, and let '+' be a literal plus.
 */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <math.h>
#include <inttypes.h>

#include "orb_json.h"
#include "orb_photo_fmt.h"
#include "orb_photo_req.h"

/* A photo name is 55 bytes, and every byte of it may arrive as three: the raw form of a name is
 * refused past that, so nothing here has to hold a longer one. */
#define GAL_NAME_RAW_MAX (3 * (ORB_GAL_NAME_MAX - 1))
/* part='s vocabulary is seven bytes; anything longer is not a part. The raw form may be three
 * times that (every byte escaped), and a longer raw value is refused before it is decoded. */
#define GAL_PART_RAW_MAX 21

/* ---- the query string (design §5) ------------------------------------------------------ */

/* One segment of `*pp` ("a=b", or "a" with no '=': a present empty value): the key's span, the
 * value's span, and the cursor moved past the '&'. False at the end of the string. A segment with
 * no '=' has an empty value AT the key's end, so no byte is ever read past the NUL. */
static bool q_seg(const char **pp, const char **key, size_t *klen, const char **val, size_t *vlen)
{
    const char *p = *pp;
    if (*p == '\0') return false;
    const char *amp = strchr(p, '&');
    const size_t seg = amp ? (size_t)(amp - p) : strlen(p);
    const char *eq = memchr(p, '=', seg);
    *key = p;
    *klen = eq ? (size_t)(eq - p) : seg;
    *val = eq ? eq + 1 : p + seg;
    *vlen = eq ? seg - *klen - 1 : 0;
    *pp = amp ? amp + 1 : p + seg;
    return true;
}

/* Whole keys only: "name" is not "xname" and not "name2". */
static bool q_key_eq(const char *seg, size_t n, const char *key)
{
    const size_t kl = strlen(key);
    return kl == n && memcmp(seg, key, kl) == 0;
}

int gal_q_raw(const char *query, const char *key, char *out, size_t cap)
{
    if (query == NULL || key == NULL || key[0] == '\0' || out == NULL || cap == 0) return -1;
    int found = 0;
    const char *p = query;
    const char *k, *v;
    size_t kl, vl;
    while (q_seg(&p, &k, &kl, &v, &vl)) {
        if (!q_key_eq(k, kl, key)) continue;
        if (found) return -1;                    /* the key twice or more: no answer */
        if (vl + 1 > cap) return -1;             /* the value does not fit cap - 1 */
        memcpy(out, v, vl);
        out[vl] = '\0';
        found = 1;
    }
    return found;
}

static int pct_hex(int c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

bool gal_pct_decode(const char *in, char *out, size_t cap)
{
    if (in == NULL || out == NULL || cap == 0) return false;
    size_t o = 0;
    for (const char *p = in; *p != '\0'; p++) {
        if (*p != '%') {
            if (o + 1 >= cap) return false;
            out[o++] = *p;
            continue;
        }
        /* Only the first digit is read before we know there is a second: at the end of the
         * string p[1] is the NUL, and p[2] would be one past it. */
        const int a = pct_hex((unsigned char)p[1]);
        const int b = a < 0 ? -1 : pct_hex((unsigned char)p[2]);
        if (a < 0 || b < 0) return false;                      /* a short or non-hex escape */
        const int v = a * 16 + b;
        if (v == 0) return false;                              /* NUL is in no value */
        if (o + 1 >= cap) return false;
        out[o++] = (char)v;        /* a '/' lands here: the name rule below is what refuses it */
        p += 2;
    }
    out[o] = '\0';
    return true;
}

gal_qerr_t gal_q_name(const char *query, char out[ORB_GAL_NAME_MAX])
{
    if (query == NULL || out == NULL) return GAL_Q_MISSING;
    char raw[GAL_NAME_RAW_MAX + 1];
    char dec[GAL_NAME_RAW_MAX + 1];            /* a plain-ASCII name arrives unshrunk */
    bool found = false;
    const char *p = query;
    const char *k, *v;
    size_t kl, vl;
    while (q_seg(&p, &k, &kl, &v, &vl)) {
        if (!q_key_eq(k, kl, "name")) continue;
        if (found) return GAL_Q_TWICE;
        if (vl > GAL_NAME_RAW_MAX) return GAL_Q_BAD_NAME;      /* past 3 * 55 raw bytes */
        memcpy(raw, v, vl);
        raw[vl] = '\0';
        found = true;
    }
    if (!found) return GAL_Q_MISSING;
    if (!gal_pct_decode(raw, dec, sizeof dec))
        return GAL_Q_BAD_ESCAPE;
    if (!gal_photo_path_ok(dec)) return GAL_Q_BAD_NAME;    /* gal8-3: a folder photo's path */
    memcpy(out, dec, strlen(dec) + 1);
    return GAL_Q_OK;
}

/* lower-case for the two case-insensitive rules below (the card's own names are case-sensitive) */
static char lc(char c)
{
    return (c >= 'A' && c <= 'Z') ? (char)(c + (char)('a' - 'A')) : c;
}

/* `low` (lowercase ascii) anywhere in s, either case */
static bool ci_has(const char *s, const char *low)
{
    const size_t nl = strlen(low);
    for (const char *p = s; *p != '\0'; p++) {
        size_t i = 0;
        while (i < nl && p[i] != '\0' && lc(p[i]) == low[i]) i++;
        if (i == nl) return true;
    }
    return false;
}

/* `low` (lowercase ascii) as the very end of s, either case */
static bool ci_ends(const char *s, const char *low)
{
    const size_t sl = strlen(s), nl = strlen(low);
    if (sl < nl) return false;
    for (size_t i = 0; i < nl; i++)
        if (lc(s[sl - nl + i]) != low[i]) return false;
    return true;
}

bool gal_upload_name_ok(const char *name)
{
    if (!gal_photo_path_ok(name)) return false;     /* gal8: `<album>/<name>` files it there */
    if (ci_has(name, ".tmp")) return false;     /* the worker's walk would never show it */
    return ci_ends(name, ".jpg") || ci_ends(name, ".jpeg");
}

gal_part_t gal_q_part(const char *query)
{
    if (query == NULL) return GAL_PART_NONE;
    char raw[GAL_PART_RAW_MAX + 2];
    const int r = gal_q_raw(query, "part", raw, sizeof raw);
    if (r != 1) return GAL_PART_NONE;                       /* absent, twice, or not a part */
    char val[GAL_PART_RAW_MAX + 1];
    if (!gal_pct_decode(raw, val, sizeof val)) return GAL_PART_NONE;  /* once, then compare */
    if (!strcmp(val, "orig")) return GAL_PART_ORIG;
    if (!strcmp(val, "preview")) return GAL_PART_PREVIEW;
    if (!strcmp(val, "crop")) return GAL_PART_CROP;
    return GAL_PART_NONE;
}

uint32_t gal_part_cap(gal_part_t p)
{
    switch (p) {
    case GAL_PART_ORIG:    return 16u * 1024u * 1024u;
    case GAL_PART_PREVIEW: return 512u * 1024u;
    case GAL_PART_CROP:    return 256u * 1024u;
    default:               return 0;                        /* GAL_PART_NONE */
    }
}

/* ---- the body's shape (design §5, §7's step 2) ----------------------------------------- */

gal_body_t gal_body_gate(size_t content_len, bool has_transfer_encoding, size_t cap)
{
    if (has_transfer_encoding) return GAL_BODY_CHUNKED;      /* whatever Content-Length says */
    if (content_len == 0) return GAL_BODY_NO_LENGTH;
    if (content_len > cap) return GAL_BODY_TOO_LARGE;
    return GAL_BODY_OK;
}

bool gal_jpeg_head_ok(const uint8_t *p, size_t n)
{
    return p != NULL && n >= 3 && p[0] == 0xFFu && p[1] == 0xD8u && p[2] == 0xFFu;
}

/* ---- the crop POST's body (design §5's grammar, §6's route) ---------------------------- */

enum { CB_SIZE = 0, CB_CX, CB_CY, CB_ZOOM, CB_ROT, CB_AUTO, CB_N };
static const char *const CB_NAME[CB_N] = { "size", "cx", "cy", "zoom", "rot", "auto" };

/* An unknown member's name must outlive this frame for the handler to echo it back, and only a
 * key orb_json had to cut is unknown by anything but a literal of this file — and the five
 * members this grammar knows all name themselves statically. One server task answers at a time
 * and every refusal ends its request at once, so one small buffer holds the one text at a time. */
static char s_cut_key[ORB_JSON_KEY_MAX + 1];

static gal_cb_t cb_no(gal_cb_t why, const char *f, const char **field)
{
    *field = f;
    return why;
}

/* A member's value, as this grammar allows it: a number of the right shape and range, or (for
 * `auto` alone) `true`. Anything else — a nested container, a string, null, false, a number off
 * the integer lattice where one is owed or outside its range — is BAD_VALUE for that member. */
static bool cb_value_ok(int m, int32_t type, const orb_json_tok_t *t)
{
    const double d = t->num;
    if (m == CB_AUTO) return type == ORB_JSON_TRUE;
    if (type != ORB_JSON_NUM || !isfinite(d)) return false;
    switch (m) {
    case CB_SIZE: return d >= 1.0 && d <= 4294967295.0 && d == floor(d);
    case CB_CX:   return d >= 0.0 && d <= 1.0;
    case CB_CY:   return d >= 0.0 && d <= 1.0;
    case CB_ZOOM: return d >= 1.0 && d <= 16.0;
    default:      return d >= 0.0 && d <= 3.0 && d == floor(d);   /* CB_ROT */
    }
}

gal_cb_t gal_crop_body(const char *buf, size_t len, gal_crop_t *out, const char **field)
{
    if (field == NULL || out == NULL) return GAL_CB_BAD_JSON;
    *field = "";
    if (buf == NULL) return GAL_CB_BAD_JSON;

    orb_json_t j;
    orb_json_tok_t t;
    orb_json_begin(&j, buf, len);
    int32_t r = orb_json_next(&j, &t);
    if (r != ORB_JSON_OBJ)                             /* shape first: the body is one object */
        return r == ORB_JSON_ARR ? GAL_CB_NOT_OBJECT : GAL_CB_BAD_JSON;

    bool seen[CB_N];
    double v[CB_N];
    memset(seen, 0, sizeof seen);
    memset(v, 0, sizeof v);

    /* One event per member: orb_json hands a member's key and its value together, so the
     * event's type IS the value's kind (a container event opens a value this grammar refuses,
     * and skipping it whole is what keeps the next member's key the next event's). */
    for (;;) {
        r = orb_json_next(&j, &t);
        if (r == ORB_JSON_ERROR) return GAL_CB_BAD_JSON;
        if (r == ORB_JSON_OBJ_END) break;                     /* the root closed */
        if (r == ORB_JSON_ARR_END || r == ORB_JSON_END) return GAL_CB_BAD_JSON;

        int m = -1;
        if (!t.key_trunc) {
            for (int i = 0; i < CB_N; i++)
                if (!strcmp(t.key, CB_NAME[i])) { m = i; break; }
        }
        if (m < 0) {                                /* unknown, or a key the tokenizer cut */
            snprintf(s_cut_key, sizeof s_cut_key, "%s", t.key);
            return cb_no(GAL_CB_UNKNOWN, s_cut_key, field);
        }
        if (seen[m]) return cb_no(GAL_CB_DUPLICATE, CB_NAME[m], field);
        seen[m] = true;

        if (r == ORB_JSON_OBJ || r == ORB_JSON_ARR)   /* a nested container is not a value */
            r = orb_json_skip(&j);                    /* read whole, so the next key stays a key */
        if (r == ORB_JSON_ERROR) return GAL_CB_BAD_JSON;
        if (!cb_value_ok(m, r, &t)) return cb_no(GAL_CB_BAD_VALUE, CB_NAME[m], field);
        v[m] = t.num;
    }

    /* Nothing but whitespace after the object. The tokenizer answers END at the root's close and
     * reads no further, so the tail is this function's own to look at. */
    for (const char *p = j.p; p < j.end; p++) {
        const char c = *p;
        if (c == ' ' || c == '\t' || c == '\n' || c == '\r') continue;
        return GAL_CB_BAD_JSON;
    }

    if (seen[CB_AUTO]) {
        /* `auto` is the whole body beside `size`, or nothing: beside a number it is an unknown
         * member wearing a known name, which is the sentence the editor needs. */
        if (seen[CB_CX] || seen[CB_CY] || seen[CB_ZOOM] || seen[CB_ROT])
            return cb_no(GAL_CB_UNKNOWN, CB_NAME[CB_AUTO], field);
        if (!seen[CB_SIZE])
            return cb_no(GAL_CB_MISSING, CB_NAME[CB_SIZE], field);
        memset(out, 0, sizeof *out);                   /* §5: AUTO carries no geometry */
        out->size = (uint32_t)v[CB_SIZE];              /* §5: AUTO fills out->size and the flag */
        out->auto_crop = true;
        return GAL_CB_AUTO;
    }
    for (int i = 0; i <= CB_ROT; i++)
        if (!seen[i]) return cb_no(GAL_CB_MISSING, CB_NAME[i], field);

    memset(out, 0, sizeof *out);           /* the struct is written only now, on an accepted body */
    out->size = (uint32_t)v[CB_SIZE];
    out->cx = (float)v[CB_CX];
    out->cy = (float)v[CB_CY];
    out->zoom = (float)v[CB_ZOOM];
    out->rot = (int)v[CB_ROT];
    out->auto_crop = false;
    return GAL_CB_OK;
}

/* ---- the list's row (design §6) -------------------------------------------------------- */

size_t gal_json_esc(const char *s, char *out, size_t cap)
{
    if (s == NULL || out == NULL || cap == 0) return 0;
    size_t o = 0;
    for (const char *p = s; *p != '\0'; p++) {
        const unsigned char c = (unsigned char)*p;
        char tmp[8];
        int k = 1;
        tmp[0] = (char)c;
        if (c == '"' || c == '\\') { tmp[0] = '\\'; tmp[1] = (char)c; k = 2; }
        else if (c == '\n') { tmp[0] = '\\'; tmp[1] = 'n'; k = 2; }
        else if (c == '\r') { tmp[0] = '\\'; tmp[1] = 'r'; k = 2; }
        else if (c == '\t') { tmp[0] = '\\'; tmp[1] = 't'; k = 2; }
        else if (c < 0x20) k = snprintf(tmp, sizeof tmp, "\\u%04X", c);
        if (k <= 0 || o + (size_t)k + 1 > cap) return 0;    /* no room: nothing is promised */
        memcpy(out + o, tmp, (size_t)k);
        o += (size_t)k;
    }
    out[o] = '\0';
    return o;
}

const char *gal_status_word(uint8_t status)
{
    switch (status) {
    case GAL_PENDING: return "pending";
    case GAL_READY:   return "ready";
    case GAL_UNSUP:   return "unsupported";
    case GAL_FAILED:  return "failed";
    case GAL_PARKED:  return "parked";
    default:          return "?";
    }
}

const char *gal_reason_word(uint8_t reason)
{
    switch (reason) {
    case GAL_R_NONE:             return "";
    case GAL_R_NOT_JPEG:         return "not_jpeg";
    case GAL_R_PROGRESSIVE:      return "progressive";
    case GAL_R_UNSUPPORTED_JPEG: return "unsupported_jpeg";
    case GAL_R_TOO_SMALL:        return "too_small";
    case GAL_R_READ:             return "read";
    case GAL_R_TRUNC:            return "trunc";
    case GAL_R_WRITE:            return "write";
    default:                     return "?";
    }
}

size_t gal_list_row(const gal_row_t *row, const gal_crop_ent_t *crop, bool first,
                    char *out, size_t cap)
{
    if (row == NULL || out == NULL || cap == 0) return 0;
    /* The worst case for a name is every byte escaped to six ("\u00XX" is five for a control,
     * a backslash or a quote two); the fixed text beside it is the longest status and reason
     * words, a full size, the key's twelve hexes and a crop's four %.9g numbers. */
    char esc[6 * ORB_GAL_NAME_MAX];
    char cropstr[96];
    char tmp[1024];
    const bool joined = crop != NULL && crop->crop.size == row->size;

    if (gal_json_esc(row->name, esc, sizeof esc) == 0 && row->name[0] != '\0') return 0;
    if (joined)
        snprintf(cropstr, sizeof cropstr, "{\"cx\":%.9g,\"cy\":%.9g,\"zoom\":%.9g,\"rot\":%d}",
                 (double)crop->crop.cx, (double)crop->crop.cy,
                 (double)crop->crop.zoom, crop->crop.rot);
    else
        snprintf(cropstr, sizeof cropstr, "null");   /* no row, or a row for another size */

    const int k = snprintf(tmp, sizeof tmp,
                           "%s{\"name\":\"%s\",\"size\":%" PRIu32 ",\"key\":\"%.12s\","
                           "\"status\":\"%s\",\"reason\":\"%s\",\"fails\":%" PRIu8 ",\"crop\":%s}",
                           first ? "" : ",", esc, row->size, row->key,
                           gal_status_word(row->status), gal_reason_word(row->reason),
                           row->fails, cropstr);
    if (k <= 0 || (size_t)k + 1 > cap) return 0;
    memcpy(out, tmp, (size_t)k + 1);
    return (size_t)k;
}

/* gal8-3: the album routes' bodies, in crop's grammar — one object, the orb_json tokenizer, one
 * event per member, nothing but whitespace after it — over three string members. A member this
 * grammar does not know, a second spelling of one it does, a value that is not a string or that
 * the tokenizer cut, and a member the route did not ask for are all refusals: the route answers
 * every one of them with the same 400. Strings land verbatim; the name rules are the route's. */
static const char *const AB_NAME[GAL_AB_N] = { "name", "from", "to" };

gal_ab_t gal_album_body(const char *buf, size_t len, unsigned want, gal_album_body_t *out)
{
    if (out == NULL) return GAL_AB_BAD_JSON;
    memset(out, 0, sizeof *out);
    if (buf == NULL) return GAL_AB_BAD_JSON;
    orb_json_t j;
    orb_json_tok_t t;
    orb_json_begin(&j, buf, len);
    int32_t r = orb_json_next(&j, &t);
    if (r != ORB_JSON_OBJ) return r == ORB_JSON_ARR ? GAL_AB_NOT_OBJECT : GAL_AB_BAD_JSON;
    for (;;) {
        r = orb_json_next(&j, &t);
        if (r == ORB_JSON_ERROR) return GAL_AB_BAD_JSON;
        if (r == ORB_JSON_OBJ_END) break;
        if (r == ORB_JSON_ARR_END || r == ORB_JSON_END) return GAL_AB_BAD_JSON;
        int m = -1;
        if (!t.key_trunc)
            for (int i = 0; i < GAL_AB_N; i++)
                if (!strcmp(t.key, AB_NAME[i])) { m = i; break; }
        if (m < 0 || !(want & (1u << m))) return GAL_AB_UNKNOWN;
        if (out->seen & (1u << m)) return GAL_AB_DUPLICATE;
        out->seen |= 1u << m;
        if (r != ORB_JSON_STR) return GAL_AB_BAD_VALUE;   /* a container too: no skip owed */
        char *dst = m == GAL_AB_NAME ? out->name : m == GAL_AB_FROM ? out->from : out->to;
        if (t.str_trunc || strlen(t.str) >= ORB_GAL_NAME_MAX)
            memcpy(dst, "/", 2);              /* a string no name can be: the route's "bad name" */
        else
            memcpy(dst, t.str, strlen(t.str) + 1);
    }
    for (const char *p = j.p; p < j.end; p++) {
        const char c = *p;
        if (c == ' ' || c == '\t' || c == '\n' || c == '\r') continue;
        return GAL_AB_BAD_JSON;
    }
    if (out->seen != want) return GAL_AB_MISSING;
    return GAL_AB_OK;
}
