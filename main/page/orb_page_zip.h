/* orb_page_zip.h — the bounded zip reader behind a page (gal5-design §3.5): it proves a region
 * is a zip this orb admits and frames one deflated member as a gzip body, and it is the only
 * thing that decides which bytes of somebody else's file reach the network.
 *
 * Pure C, the pattern of main/page/orb_page_rules.h: no IDF include, no allocator, nothing
 * inflated. Every offset is proved against the region's size before it is read and against
 * `cd_off` before it is named, in uint64; the only I/O is the caller's read callback, which is
 * never asked for a range past `size`. tools/host_page_test.py compiles the .c verbatim and
 * hands it regions damaged by byte surgery, one fault each. */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* §3.5: the central directory arrives in one piece, so it is capped at the caller's one PSRAM
 * buffer. UNCOMP_MAX is §3.5's own bound on what a member may turn into. */
#define ORB_PZ_CD_MAX      32768u           /* the central directory's cap: one piece */
#define ORB_PZ_UNCOMP_MAX  (8u * 1024u * 1024u)
#define ORB_PZ_GZ_HEAD     10u
#define ORB_PZ_GZ_TAIL     8u
/* The member's name cap: "page/" + a page path. The suite pins that it equals
 * ORB_PAGE_MEMBER_MAX, which lives in orb_page_rules.h — this header must not include it. */
#define ORB_PZ_NAME_MAX    96u

/* Read n bytes at off into dst. 0 on success; any other value is an I/O failure. The reader
 * never asks for a range past `size`, and the callback must refuse one if asked. */
typedef int (*orb_pz_read_fn)(void *ctx, uint32_t off, uint8_t *dst, uint32_t n);

typedef enum {
    ORB_PZ_OK = 0,
    ORB_PZ_NOT_FOUND,  /* no record of that name */
    ORB_PZ_BAD,        /* the region is not a zip this reader admits, or it lies */
    ORB_PZ_STORED,     /* the member exists but is not deflated */
    ORB_PZ_DUP,        /* two records carry the wanted name */
    ORB_PZ_IO,         /* the callback failed */
} orb_pz_res_t;

typedef struct {
    uint32_t data_off;     /* region-relative start of the deflate stream */
    uint32_t comp_size;
    uint32_t uncomp_size;
    uint32_t crc32;
} orb_pz_entry_t;

/* scratch must hold ORB_PZ_CD_MAX bytes (the caller's one PSRAM piece buffer). `why`, when
 * not NULL, gets a static sentence naming the first proof that failed ("" on OK). */
orb_pz_res_t orb_pz_find(orb_pz_read_fn rd, void *ctx, uint32_t size, uint8_t *scratch,
                         uint32_t scratch_size, const char *member, orb_pz_entry_t *out,
                         const char **why);

void orb_pz_gzip_head(uint8_t out[ORB_PZ_GZ_HEAD]);           /* 1f 8b 08 00 00 00 00 00 00 ff */
void orb_pz_gzip_tail(const orb_pz_entry_t *e, uint8_t out[ORB_PZ_GZ_TAIL]);  /* crc32 LE, uncomp LE */

#ifdef __cplusplus
}
#endif
