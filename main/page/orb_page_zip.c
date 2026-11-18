/* orb_page_zip.c — the proofs of gal5-design §3.5, in the order the design lists them; see the
 * header for what the module is for.
 *
 * The region is bytes a computer wrote. Nothing here trusts a number it reads: each one is
 * bounded before it is used, every sum is done in uint64 against the region's size and the
 * central directory's start, and the first proof that fails names itself in `why` and stops.
 * The reader allocates nothing, inflates nothing, and asks the callback for four ranges at most:
 * the end record, the central directory in one call, one local header, one name.
 */
#include "orb_page_zip.h"

#include <string.h>

#define EOCD_SIG   0x06054b50u    /* "PK\5\6", the end of central directory record */
#define CEN_SIG    0x02014b50u    /* "PK\1\2", a central directory record */
#define LOC_SIG    0x04034b50u    /* "PK\3\4", a local file header */
#define EOCD_BYTES 22u
#define CEN_BYTES  46u
#define LOC_BYTES  30u
#define METHOD_DEFLATE 8u

static uint16_t ld16(const uint8_t *p)
{
    return (uint16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}

static uint32_t ld32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) |
           ((uint32_t)p[3] << 24);
}

/* Every refusal ends here: the result the design names for it, and the sentence that says
 * which proof spoke. */
static orb_pz_res_t refuse(orb_pz_res_t r, const char *msg, const char **why)
{
    if (why != NULL)
        *why = msg;
    return r;
}

orb_pz_res_t orb_pz_find(orb_pz_read_fn rd, void *ctx, uint32_t size, uint8_t *scratch,
                         uint32_t scratch_size, const char *member, orb_pz_entry_t *out,
                         const char **why)
{
    if (why != NULL)
        *why = "";
    if (out != NULL)
        memset(out, 0, sizeof *out);
    if (rd == NULL || scratch == NULL || member == NULL || out == NULL)
        return refuse(ORB_PZ_BAD, "a null argument", why);
    if (size < EOCD_BYTES)
        return refuse(ORB_PZ_BAD, "the region is smaller than an end record", why);
    if (scratch_size < ORB_PZ_CD_MAX)
        return refuse(ORB_PZ_BAD, "the scratch buffer is smaller than one piece", why);
    const size_t mlen = strlen(member);
    if (mlen == 0 || mlen > ORB_PZ_NAME_MAX)
        return refuse(ORB_PZ_BAD, "the wanted name is empty or longer than a member", why);

    /* --- the end record: the region's last 22 bytes, no comment (the SDK writes none) --- */
    uint8_t eocd[EOCD_BYTES];
    if (rd(ctx, size - EOCD_BYTES, eocd, EOCD_BYTES) != 0)
        return refuse(ORB_PZ_IO, "the end record could not be read", why);
    if (ld32(eocd) != EOCD_SIG)
        return refuse(ORB_PZ_BAD, "no end record at the end of the region", why);
    if (ld16(eocd + 20) != 0u)
        return refuse(ORB_PZ_BAD, "the region carries a zip comment", why);
    if (ld16(eocd + 4) != 0u || ld16(eocd + 6) != 0u)
        return refuse(ORB_PZ_BAD, "the end record names another disk", why);
    const uint16_t count = ld16(eocd + 8), total = ld16(eocd + 10);
    if (count != total)
        return refuse(ORB_PZ_BAD, "the end record's two entry counts disagree", why);
    const uint32_t cd_size = ld32(eocd + 12), cd_off = ld32(eocd + 16);
    if (count == 0xFFFFu || cd_size == 0xFFFFFFFFu || cd_off == 0xFFFFFFFFu)
        return refuse(ORB_PZ_BAD, "zip64 is not a zip this reader admits", why);
    if ((uint64_t)cd_off + (uint64_t)cd_size != (uint64_t)size - EOCD_BYTES)
        return refuse(ORB_PZ_BAD, "the central directory does not end where the region does", why);
    if (cd_size > ORB_PZ_CD_MAX)
        return refuse(ORB_PZ_BAD, "the central directory is larger than one piece", why);
    if ((uint64_t)CEN_BYTES * (uint64_t)total > (uint64_t)cd_size)
        return refuse(ORB_PZ_BAD, "the entry count does not fit the directory", why);

    if (cd_size != 0u && rd(ctx, cd_off, scratch, cd_size) != 0)
        return refuse(ORB_PZ_IO, "the central directory could not be read", why);
    /* --- the walk: every record's fixed part and its variable parts inside cd_size, and the
     * walk ends exactly at cd_size after `total` records. --- */
    uint32_t pos = 0;
    const uint8_t *rec = NULL;
    for (uint32_t k = 0; k < total; k++) {
        if ((uint64_t)pos + CEN_BYTES > (uint64_t)cd_size)
            return refuse(ORB_PZ_BAD, "a record's fixed part runs past the central directory",
                          why);
        const uint8_t *r = scratch + pos;
        if (ld32(r) != CEN_SIG)
            return refuse(ORB_PZ_BAD, "a central record's signature is not PK 1 2", why);
        const uint16_t nlen = ld16(r + 28), xlen = ld16(r + 30), clen = ld16(r + 32);
        const uint64_t rec_bytes = (uint64_t)CEN_BYTES + nlen + xlen + clen;
        if ((uint64_t)pos + rec_bytes > (uint64_t)cd_size)
            return refuse(ORB_PZ_BAD, "a record's fields run past the central directory", why);
        if ((size_t)nlen == mlen && memcmp(r + CEN_BYTES, member, mlen) == 0) {
            if (rec != NULL)
                return refuse(ORB_PZ_DUP, "two central records name the wanted member", why);
            rec = r;
            /* --- that record, §3.5's own bounds --- */
            const uint16_t flag = ld16(r + 8), method = ld16(r + 10);
            if (ld32(r + 20) == 0xFFFFFFFFu || ld32(r + 24) == 0xFFFFFFFFu ||
                ld32(r + 42) == 0xFFFFFFFFu)
                return refuse(ORB_PZ_BAD, "zip64 is not a zip this reader admits", why);
            if (method == 0u)
                return refuse(ORB_PZ_STORED, "the wanted member is stored, not deflated", why);
            if (method != METHOD_DEFLATE)
                return refuse(ORB_PZ_BAD, "the wanted member's method is not deflate", why);
            if ((flag & 0x0001u) != 0u)
                return refuse(ORB_PZ_BAD, "the wanted member is flagged encrypted", why);
            if ((flag & 0x0008u) != 0u)
                return refuse(ORB_PZ_BAD, "the wanted member carries a data descriptor", why);
            if (ld32(r + 20) < 2u)
                return refuse(ORB_PZ_BAD, "the wanted member's data is under two bytes", why);
            if ((uint64_t)ld32(r + 24) > (uint64_t)ORB_PZ_UNCOMP_MAX)
                return refuse(ORB_PZ_BAD, "the wanted member expands past eight mebibytes", why);
            if ((uint64_t)ld32(r + 42) + LOC_BYTES > (uint64_t)cd_off)
                return refuse(ORB_PZ_BAD, "the local header is not inside the data area", why);
        }
        pos += (uint32_t)rec_bytes;
    }
    if (pos != cd_size)
        return refuse(ORB_PZ_BAD, "the walk ends away from the directory's end", why);
    if (rec == NULL)
        return refuse(ORB_PZ_NOT_FOUND, "no record names the wanted member", why);

    /* --- that record's local header, proved against the record --- */
    const uint32_t cd_crc = ld32(rec + 16), cd_comp = ld32(rec + 20);
    const uint32_t cd_uncomp = ld32(rec + 24), lho = ld32(rec + 42);
    const uint16_t cd_nlen = ld16(rec + 28);
    uint8_t lh[LOC_BYTES];
    if (rd(ctx, lho, lh, LOC_BYTES) != 0)
        return refuse(ORB_PZ_IO, "the local header could not be read", why);
    if (ld32(lh) != LOC_SIG)
        return refuse(ORB_PZ_BAD, "the local header's signature is not PK 3 4", why);
    if (ld16(lh + 8) != ld16(rec + 10))
        return refuse(ORB_PZ_BAD, "the local header's method differs from the record", why);
    if (ld32(lh + 14) != cd_crc)
        return refuse(ORB_PZ_BAD, "the local header's CRC differs from the record", why);
    if (ld32(lh + 18) != cd_comp)
        return refuse(ORB_PZ_BAD, "the local header's data size differs from the record", why);
    if (ld32(lh + 22) != cd_uncomp)
        return refuse(ORB_PZ_BAD, "the local header's plain size differs from the record", why);
    const uint16_t lnlen = ld16(lh + 26), lxlen = ld16(lh + 28);
    if (lnlen != cd_nlen)
        return refuse(ORB_PZ_BAD, "the local header's name length differs from the record", why);
    if ((uint64_t)lho + LOC_BYTES + (uint64_t)lnlen > (uint64_t)cd_off)
        return refuse(ORB_PZ_BAD, "the local name runs past the data area", why);
    uint8_t nm[ORB_PZ_NAME_MAX];
    if (rd(ctx, lho + LOC_BYTES, nm, lnlen) != 0)
        return refuse(ORB_PZ_IO, "the local name could not be read", why);
    if (memcmp(nm, member, mlen) != 0)
        return refuse(ORB_PZ_BAD, "the local header names a different member", why);

    /* --- where the deflate stream is, and that it fits: the only two numbers gal5-2 sends.
     * The local extra field is never read; only its length enters data_off. --- */
    const uint64_t data = (uint64_t)lho + LOC_BYTES + (uint64_t)lnlen + (uint64_t)lxlen;
    if (data > (uint64_t)cd_off)
        return refuse(ORB_PZ_BAD, "the member's data starts past the data area", why);
    if (data + (uint64_t)cd_comp > (uint64_t)cd_off)
        return refuse(ORB_PZ_BAD, "the member's data runs past the data area", why);

    out->data_off = (uint32_t)data;
    out->comp_size = cd_comp;
    out->uncomp_size = cd_uncomp;
    out->crc32 = cd_crc;
    return ORB_PZ_OK;
}
/* §3.3 rule 5's gzip framing. The header says "deflate, no name, no mtime, unknown OS"; the
 * trailer is the central directory's own CRC-32 and plain size, little endian, so the answer a
 * browser assembles is the byte string the region's CRC covered at store time. */
void orb_pz_gzip_head(uint8_t out[ORB_PZ_GZ_HEAD])
{
    out[0] = 0x1fu;
    out[1] = 0x8bu;
    out[2] = 0x08u;
    out[3] = 0x00u;
    out[4] = 0x00u;
    out[5] = 0x00u;
    out[6] = 0x00u;
    out[7] = 0x00u;
    out[8] = 0x00u;
    out[9] = 0xffu;
}

void orb_pz_gzip_tail(const orb_pz_entry_t *e, uint8_t out[ORB_PZ_GZ_TAIL])
{
    if (e == NULL) {
        for (unsigned i = 0; i < ORB_PZ_GZ_TAIL; i++)
            out[i] = 0u;
        return;
    }
    out[0] = (uint8_t)(e->crc32 & 0xFFu);
    out[1] = (uint8_t)((e->crc32 >> 8) & 0xFFu);
    out[2] = (uint8_t)((e->crc32 >> 16) & 0xFFu);
    out[3] = (uint8_t)((e->crc32 >> 24) & 0xFFu);
    out[4] = (uint8_t)(e->uncomp_size & 0xFFu);
    out[5] = (uint8_t)((e->uncomp_size >> 8) & 0xFFu);
    out[6] = (uint8_t)((e->uncomp_size >> 16) & 0xFFu);
    out[7] = (uint8_t)((e->uncomp_size >> 24) & 0xFFu);
}

