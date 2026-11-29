/* orb_sig.c — the signature checker, the C twin of tools/orbsign.py verify-*.
 *
 * Rules are docs/signing.md §2 (firmware SBv2 sector) and §3 (.orbapp trailer);
 * the verdict names, the order of the checks and the `why` sentences are the
 * same in both twins, and tools/host_sig_test.py runs every case through both.
 * mbedTLS does the maths: SHA-256, `pk` parse of the trusted DER, RSA-PSS with
 * an exact 32-byte salt (mbedtls_rsa_rsassa_pss_verify_ext) and ECDSA over the
 * P-256 group (mbedtls_ecdsa_verify) on raw r||s. No ESP-IDF header lives here
 * UNGUARDED: the one below (esp_attr.h, for the scratch buffers' PSRAM home) is
 * closed on ESP_PLATFORM and the host build sees the plain translation unit it
 * always saw — the file that ships is the file the host suite compiles.
 */
#include <stdio.h>
#include <string.h>

#if defined(ESP_PLATFORM)
#include "esp_attr.h"
#else
#define EXT_RAM_BSS_ATTR   /* the host build keeps its plain .bss */
#endif

#include "mbedtls/ecp.h"
#include "mbedtls/ecdsa.h"
#include "mbedtls/pk.h"
#include "mbedtls/rsa.h"
#include "mbedtls/sha256.h"

#include "orb_sig.h"

/* The two checks stream through the static buffers below, and the orb runs them from two
 * tasks: POST /api/v1/ota on the httpd task and an app install on the install worker. One
 * mutex makes them take turns; the host build (one thread) needs none. */
#if defined(ESP_PLATFORM)
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
static StaticSemaphore_t s_lock_buf;
static SemaphoreHandle_t s_lock;
static portMUX_TYPE      s_lock_init = portMUX_INITIALIZER_UNLOCKED;
static void sig_lock(void)
{
    if (!s_lock) {
        taskENTER_CRITICAL(&s_lock_init);
        if (!s_lock) s_lock = xSemaphoreCreateMutexStatic(&s_lock_buf);
        taskEXIT_CRITICAL(&s_lock_init);
    }
    xSemaphoreTake(s_lock, portMAX_DELAY);
}
static void sig_unlock(void) { xSemaphoreGive(s_lock); }
#else
static void sig_lock(void) {}
static void sig_unlock(void) {}
#endif

#define IMG_HDR_BYTES   24
#define SEG_HDR_BYTES    8
#define IMG_MAGIC      0xE9
#define MAX_SEGMENTS      16
#define SECTOR_SIZE    4096
#define SIG_BLOCK_SIZE 1216
#define SIG_BLOCKS        3
#define SB_MAGIC       0xE7
#define SB_VERSION_RSA 0x02
#define SB_VERSION_ECDSA 0x03
#define APP_DESC_MAGIC 0xABCD5432u
#define APP_DESC_OFF      32   /* first segment, right after its 8-byte header */
#define APP_VER_OFF       48   /* esp_app_desc_t.version */
#define TRAILER_MAGIC  "ORBSIG01"
#define TRAILER_MIN     120    /* header(4) + one app record(36+64) + footer(16) */
#define TRAILER_MAX    1700    /* header(4) + four release records(4*420) + footer(16) */
/* the .orbapp fixed header, tools/orbapp.py's layout: the identity the signed
 * message must carry (docs/signing.md §3) lives in it, not in the caller's mouth */
#define ORBAPP_MAGIC   0x415247u
#define ORBAPP_FORMAT  4
#define ORBAPP_HDR_BYTES 248
#define ORBAPP_SLUG_OFF   40
#define ORBAPP_SLUG_FIELD 24
#define ORBAPP_VER_OFF   188
#define ORBAPP_VER_FIELD 32

/* One check at a time (single-threaded by contract): fixed scratch, no malloc
 * of anything the file sizes. All six are CPU-only streaming scratch — filled by
 * the caller's read fn, read by the SHA/HMAC update and the verify — so they
 * live in PSRAM (bench F2: 7,589 B of internal .bss these six alone cost the
 * boot heap). Nothing here reaches a DMA engine directly: the S3's SHA port
 * accepts PSRAM input (IDF port/sha/dma/sha.c, esp_ptr_dma_ext_capable) and the
 * flash driver bounces non-DMA destinations internally in small pieces, so
 * esp_partition_read into s_buf and hashing it from PSRAM cost no internal
 * buffer. The mutex trio above stays internal: FreeRTOS objects cannot live in
 * PSRAM. Variables with a non-zero initialiser stay as they are, by the same
 * rule the repo already keeps for s_gate_idx. */
EXT_RAM_BSS_ATTR static uint8_t s_buf[SECTOR_SIZE];        /* streaming the signed region / body */
EXT_RAM_BSS_ATTR static uint8_t s_block[SIG_BLOCK_SIZE];   /* one SBv2 block */
EXT_RAM_BSS_ATTR static uint8_t s_trailer[TRAILER_MAX];    /* one app trailer */
EXT_RAM_BSS_ATTR static uint8_t s_be[384];                 /* block field, byte-reversed */
EXT_RAM_BSS_ATTR static uint8_t s_hash[32];
EXT_RAM_BSS_ATTR static uint8_t s_hash_paid[32];             /* M1f: the paid message's hash */
EXT_RAM_BSS_ATTR static char    s_hex[65];

static uint32_t le32(const uint8_t *p)
{
    return (uint32_t) p[0] | ((uint32_t) p[1] << 8) | ((uint32_t) p[2] << 16) |
           ((uint32_t) p[3] << 24);
}

static uint16_t le16(const uint8_t *p) { return (uint16_t) (p[0] | (p[1] << 8)); }

/* Copy the NUL-terminated string in hdr[off, off+cap) into out (out holds cap
 * bytes). -1 when the field holds no terminator or an overlong string; an
 * empty string is allowed (apps may carry version ""). */
static int hdr_field(const uint8_t *hdr, size_t off, size_t cap, char *out)
{
    size_t n = 0;
    while (n < cap && hdr[off + n] != 0) {
        if (hdr[off + n] < 0x20 || hdr[off + n] == 0x7F) {
            return -1;
        }
        out[n] = (char) hdr[off + n];
        n++;
    }
    if (n == cap) {
        return -1;
    }
    out[n] = '\0';
    return 0;
}

static void put_why(char *dst, size_t cap, const char *msg)
{
    size_t i;
    if (dst == NULL || cap == 0) {
        return;
    }
    for (i = 0; i + 1 < cap && msg[i] != '\0'; i++) {
        dst[i] = msg[i];
    }
    dst[i] = '\0';
}

/* Bounded string length (no strnlen in strict C99): cap is generous, these
 * fields come from fixed-size header words. */
static size_t bounded_len(const char *s, size_t cap)
{
    size_t n = 0;
    while (n < cap && s[n] != '\0') {
        n++;
    }
    return n;
}

static int crc32_zlib(const uint8_t *buf, size_t n)
{
    uint32_t crc = 0xFFFFFFFFu;
    size_t i;
    int j;
    for (i = 0; i < n; i++) {
        crc ^= buf[i];
        for (j = 0; j < 8; j++) {
            crc = (crc >> 1) ^ (0xEDB88320u & (uint32_t) (-(int) (crc & 1u)));
        }
    }
    return (int) (crc ^ 0xFFFFFFFFu);
}

/* Read exactly n bytes at off, after proving the window lies inside the file
 * (checked arithmetic: no addition overflows). Returns 0, or a verdict. */
static orb_sig_result_t read_at(orb_sig_read_fn rd, void *ctx, size_t file_len,
                                size_t off, void *dst, size_t n)
{
    if (off > file_len || n > file_len - off) {
        return ORB_SIG_IO;
    }
    return rd(ctx, off, dst, n) == 0 ? ORB_SIG_OK : ORB_SIG_IO;
}

static int all_ff(orb_sig_read_fn rd, void *ctx, size_t file_len, size_t off, size_t len)
{
    size_t got = 0;
    while (got < len) {
        size_t n = len - got < sizeof(s_buf) ? len - got : sizeof(s_buf);
        size_t k;
        if (read_at(rd, ctx, file_len, off + got, s_buf, n) != ORB_SIG_OK) {
            return -1;
        }
        for (k = 0; k < n; k++) {
            if (s_buf[k] != 0xFF) {
                return 0;
            }
        }
        got += n;
    }
    return 1;
}

static orb_sig_result_t stream_sha256(orb_sig_read_fn rd, void *ctx, size_t file_len,
                                      size_t off, size_t len, uint8_t out[32])
{
    mbedtls_sha256_context sha;
    orb_sig_result_t io = ORB_SIG_OK;
    size_t got = 0;
    mbedtls_sha256_init(&sha);
    if (mbedtls_sha256_starts(&sha, 0) != 0) {
        mbedtls_sha256_free(&sha);
        return ORB_SIG_NOMEM;
    }
    while (got < len && io == ORB_SIG_OK) {
        size_t n = len - got < sizeof(s_buf) ? len - got : sizeof(s_buf);
        io = read_at(rd, ctx, file_len, off + got, s_buf, n);
        if (io == ORB_SIG_OK && mbedtls_sha256_update(&sha, s_buf, n) != 0) {
            io = ORB_SIG_NOMEM;
        }
        got += n;
    }
    if (io == ORB_SIG_OK && mbedtls_sha256_finish(&sha, out) != 0) {
        io = ORB_SIG_NOMEM;
    }
    mbedtls_sha256_free(&sha);
    return io;
}

static void hex_lower(const uint8_t *in, size_t n, char *out)
{
    static const char digits[] = "0123456789abcdef";
    size_t i;
    for (i = 0; i < n; i++) {
        out[2 * i] = digits[in[i] >> 4];
        out[2 * i + 1] = digits[in[i] & 0xF];
    }
    out[2 * n] = '\0';
}

const char *orb_sig_result_name(orb_sig_result_t r)
{
    switch (r) {
        case ORB_SIG_OK:        return "ok";
        case ORB_SIG_UNSIGNED:  return "unsigned";
        case ORB_SIG_UNTRUSTED: return "untrusted";
        case ORB_SIG_DAMAGED:   return "damaged";
        case ORB_SIG_TAMPERED:  return "tampered";
        case ORB_SIG_MALFORMED: return "malformed";
        case ORB_SIG_IO:        return "io";
        default:                return "nomem";
    }
}

/* ---- trusted keys: parse, compare, verify --------------------------------- */

/* A trusted release key is RSA-3072 e=65537 by the list's own rules
 * (make_trusted_keys.py). Parse it and export n and e; -1 if the DER would not
 * parse or is not RSA — a trusted key that is not what the list promises is a
 * bug or a corruption, never a reason to accept less. */
static int load_rsa(const orb_trusted_key_t *key, mbedtls_pk_context *pk,
                    uint8_t n_be[384], uint32_t *e_out)
{
    mbedtls_rsa_context *rsa;
    uint8_t e_be[8] = { 0 };
    int ret;
    mbedtls_pk_init(pk);
    ret = mbedtls_pk_parse_public_key(pk, key->der, key->der_len);
    if (ret != 0) {
        return -1;
    }
    rsa = mbedtls_pk_rsa(*pk);
    if (rsa == NULL) {
        return -1;
    }
    if (mbedtls_rsa_get_len(rsa) != 384) {
        return -1;
    }
    ret = mbedtls_rsa_export_raw(rsa, n_be, 384, NULL, 0, NULL, 0, NULL, 0, e_be, sizeof(e_be));
    if (ret != 0) {
        return -1;
    }
    *e_out = 0;
    {
        size_t i;
        for (i = 0; i < sizeof(e_be); i++) {
            *e_out = (*e_out << 8) | e_be[i];
        }
    }
    return 0;
}

static int verify_rsa_pss(mbedtls_pk_context *pk, const uint8_t hash[32], const uint8_t sig_be[384])
{
    mbedtls_rsa_context *rsa = mbedtls_pk_rsa(*pk);
    return rsa != NULL &&
           mbedtls_rsa_rsassa_pss_verify_ext(rsa, MBEDTLS_MD_SHA256, 32, hash,
                                             MBEDTLS_MD_SHA256, 32, sig_be) == 0;
}

/* The P-256 public point out of a SubjectPublicKeyInfo DER, read the way the
 * list guarantees: a P-256 SPKI ends 03 42 00 || 04 X||Y. make_trusted_keys.py
 * refuses anything else under app/ and fleet/, so this is a shape the list
 * already vouches for, and a wrong shape fails closed. */
static int p256_point(const orb_trusted_key_t *key, uint8_t point[65])
{
    if (key->der_len < 68 || key->der == NULL) {
        return -1;
    }
    if (memcmp(key->der + key->der_len - 68, "\x03\x42\x00\x04", 4) != 0) {
        return -1;
    }
    memcpy(point, key->der + key->der_len - 65, 65);
    return 0;
}

static int verify_p256(const orb_trusted_key_t *key, const uint8_t hash[32], const uint8_t rs[64])
{
    mbedtls_ecp_group grp;
    mbedtls_ecp_point q;
    mbedtls_mpi r, s;
    uint8_t point[65];
    int ret = -1;
    if (p256_point(key, point) != 0) {
        return -1;
    }
    mbedtls_ecp_group_init(&grp);
    mbedtls_ecp_point_init(&q);
    mbedtls_mpi_init(&r);
    mbedtls_mpi_init(&s);
    if (mbedtls_ecp_group_load(&grp, MBEDTLS_ECP_DP_SECP256R1) == 0 &&
        mbedtls_ecp_point_read_binary(&grp, &q, point, sizeof(point)) == 0 &&
        mbedtls_mpi_read_binary(&r, rs, 32) == 0 &&
        mbedtls_mpi_read_binary(&s, rs + 32, 32) == 0) {
        ret = mbedtls_ecdsa_verify(&grp, hash, 32, &q, &r, &s) == 0 ? 0 : -1;
    }
    mbedtls_ecp_group_free(&grp);
    mbedtls_ecp_point_free(&q);
    mbedtls_mpi_free(&r);
    mbedtls_mpi_free(&s);
    return ret == 0 ? 0 : -1;
}

/* ---- firmware: the image, as the bootloader reads it (docs/signing.md §2) -- */

int orb_sig_fw_image_len(orb_sig_read_fn rd, void *ctx, size_t file_len, size_t *image_len,
                         char *why, size_t whysz)
{
    uint8_t hdr[IMG_HDR_BYTES];
    size_t pos = IMG_HDR_BYTES;
    uint8_t seg_count;
    orb_sig_result_t r;
    int i;
    if (image_len != NULL) {
        *image_len = 0;
    }
    put_why(why, whysz, "");
    if (file_len < IMG_HDR_BYTES) {
        put_why(why, whysz, "the file is too short to hold an image header");
        return -1;
    }
    r = read_at(rd, ctx, file_len, 0, hdr, sizeof(hdr));
    if (r != ORB_SIG_OK) {
        put_why(why, whysz, "the reader could not deliver the file");
        return -1;
    }
    if (hdr[0] != IMG_MAGIC) {
        put_why(why, whysz, "not an ESP app image (header magic)");
        return -1;
    }
    seg_count = hdr[1];
    if (seg_count == 0) {
        put_why(why, whysz, "the image declares no segments");
        return -1;
    }
    if (seg_count > MAX_SEGMENTS) {
        put_why(why, whysz, "the image declares too many segments");
        return -1;
    }
    if (hdr[23] > 1) {
        put_why(why, whysz, "the image header's hash_appended byte is neither 0 nor 1");
        return -1;
    }
    for (i = 0; i < (int) seg_count; i++) {
        uint8_t sh[SEG_HDR_BYTES];
        uint32_t dlen;
        if (file_len - pos < SEG_HDR_BYTES) {
            put_why(why, whysz, "a segment runs past the end of the file");
            return -1;
        }
        r = read_at(rd, ctx, file_len, pos, sh, sizeof(sh));
        if (r != ORB_SIG_OK) {
            put_why(why, whysz, "the reader could not deliver the file");
            return -1;
        }
        dlen = le32(sh + 4);
        /* compared against the bytes left, never added first: a 32-bit length
         * that would wrap or overrun is refused here, before any read. */
        if ((size_t) dlen > file_len - pos - SEG_HDR_BYTES) {
            put_why(why, whysz, "a segment runs past the end of the file");
            return -1;
        }
        pos += SEG_HDR_BYTES + (size_t) dlen;
    }
    if (hdr[23] == 1) {
        if (file_len - pos < 32) {
            put_why(why, whysz, "the image is missing its appended hash");
            return -1;
        }
        pos += 32;
    }
    {
        /* the checksum block: at least one byte, padded up to a 16-byte line */
        size_t pad = ((pos + 1 + 15) & ~(size_t) 15) - pos;
        if (pad > file_len - pos) {
            put_why(why, whysz, "the file ends before the image's checksum byte");
            return -1;
        }
        pos += pad;
    }
    if (image_len != NULL) {
        *image_len = pos;
    }
    return 0;
}

int orb_sig_fw_version(orb_sig_read_fn rd, void *ctx, size_t file_len, char out[32])
{
    uint8_t word[4];
    uint8_t field[32];
    size_t i;
    out[0] = '\0';
    if (file_len < APP_VER_OFF + 32) {
        return -1;
    }
    if (read_at(rd, ctx, file_len, APP_DESC_OFF, word, sizeof(word)) != ORB_SIG_OK) {
        return -1;
    }
    if (le32(word) != APP_DESC_MAGIC) {
        return -1;
    }
    if (read_at(rd, ctx, file_len, APP_VER_OFF, field, sizeof(field)) != ORB_SIG_OK) {
        return -1;
    }
    for (i = 0; i < sizeof(field); i++) {
        if (field[i] == 0) {
            break;
        }
        if (field[i] < 0x20 || field[i] > 0x7E) {
            return -1; /* a version field is printable ASCII or empty */
        }
    }
    if (i == sizeof(field)) {
        return -1; /* no NUL in 32 bytes */
    }
    memcpy(out, field, i);
    out[i] = '\0';
    return 0;
}

/* ---- firmware: the SBv2 sector verdict (docs/signing.md §2) --------------- */

/* The block's n is little-endian; a trusted key's is big-endian. Reverse into
 * scratch and compare. */
static int block_n_matches(const uint8_t *block, const uint8_t n_be[384])
{
    int i;
    for (i = 0; i < 384; i++) {
        if (block[36 + i] != n_be[383 - i]) {
            return 0;
        }
    }
    return 1;
}

static void verdict(orb_sig_verdict_t *v, orb_sig_result_t r, const char *why)
{
    v->result = r;
    put_why(v->why, sizeof(v->why), why);
}

static void fw_check_unlocked(orb_sig_read_fn rd, void *ctx, size_t file_len,
                              const orb_trusted_key_t *keys, size_t nkeys, orb_sig_verdict_t *v)
{
    size_t image_len = 0, signed_len, sector, i;
    int b, k, accepted = 0, saw_block = 0;
    uint8_t digest[32];
    orb_sig_result_t r;

    memset(v, 0, sizeof(*v));
    put_why(v->why, sizeof(v->why), "");
    if (orb_sig_fw_image_len(rd, ctx, file_len, &image_len, v->why, sizeof(v->why)) != 0) {
        v->result = ORB_SIG_MALFORMED;
        return;
    }
    signed_len = (image_len + SECTOR_SIZE - 1) & ~(size_t) (SECTOR_SIZE - 1);
    if (signed_len < image_len || signed_len > SIZE_MAX - SECTOR_SIZE) {
        verdict(v, ORB_SIG_MALFORMED, "the image is too large to sign");
        return;
    }
    if (file_len == image_len || file_len == signed_len ||
        file_len == signed_len + SECTOR_SIZE) {
        /* an unsigned build: bare image bytes, image bytes 0xFF-padded to the
         * sector edge, or either of those with an empty sector appended */
        size_t from = file_len == image_len ? image_len
                    : (file_len == signed_len ? image_len : signed_len);
        if (all_ff(rd, ctx, file_len, from, file_len - from) == 1) {
            v->body_len = signed_len;
            verdict(v, ORB_SIG_UNSIGNED, "the image carries no signature sector");
            return;
        }
    }
    if (file_len != signed_len + SECTOR_SIZE) {
        size_t d = file_len > signed_len + SECTOR_SIZE ? file_len - (signed_len + SECTOR_SIZE)
                                                       : (signed_len + SECTOR_SIZE) - file_len;
        snprintf(v->why, sizeof(v->why),
                 "the image is %u %s %s than its signed length",
                 (unsigned) d, d == 1 ? "byte" : "bytes",
                 file_len > signed_len + SECTOR_SIZE ? "longer" : "shorter");
        v->result = ORB_SIG_MALFORMED;
        return;
    }
    v->body_len = signed_len;
    r = stream_sha256(rd, ctx, file_len, 0, signed_len, digest);
    if (r != ORB_SIG_OK) {
        verdict(v, r, "the reader could not deliver the file");
        return;
    }
    sector = signed_len;
    for (b = 0; b < SIG_BLOCKS; b++) {
        const uint8_t *blk = s_block;
        uint8_t magic, version;
        uint32_t stored_crc, e;
        size_t off = sector + (size_t) b * SIG_BLOCK_SIZE;
        r = read_at(rd, ctx, file_len, off, s_block, SIG_BLOCK_SIZE);
        if (r != ORB_SIG_OK) {
            verdict(v, r, "the reader could not deliver the file");
            return;
        }
        magic = blk[0];
        if (magic != SB_MAGIC) {
            continue; /* absent */
        }
        stored_crc = le32(blk + 1196);
        if (stored_crc != (uint32_t) crc32_zlib(blk, 1196)) {
            verdict(v, ORB_SIG_DAMAGED, "a signature block is damaged (checksum mismatch)");
            return;
        }
        version = blk[1];
        if (version != SB_VERSION_RSA) {
            continue; /* present, but a key type this orb cannot trust for firmware */
        }
        saw_block = 1;
        e = le32(blk + 420);
        for (i = 0; i < nkeys; i++) {
            mbedtls_pk_context pk;
            uint8_t n_be[384];
            uint32_t key_e = 0;
            if (keys[i].role != ORB_KEY_RELEASE) {
                continue;
            }
            if (load_rsa(&keys[i], &pk, n_be, &key_e) != 0) {
                verdict(v, ORB_SIG_NOMEM, "a trusted key would not parse");
                return;
            }
            if (key_e != e || !block_n_matches(blk, n_be)) {
                mbedtls_pk_free(&pk);
                continue; /* this block is not this key's */
            }
            /* trusted: the block's own rinv and mdash are never used — the
             * digest first, the signature with the trusted key's own maths. */
            if (memcmp(blk + 4, digest, 32) != 0) {
                mbedtls_pk_free(&pk);
                verdict(v, ORB_SIG_TAMPERED, "the signature does not match the image");
                return;
            }
            for (k = 0; k < 384; k++) {
                s_be[k] = blk[812 + (383 - k)];
            }
            if (!verify_rsa_pss(&pk, digest, s_be)) {
                mbedtls_pk_free(&pk);
                verdict(v, ORB_SIG_TAMPERED, "the signature does not match the image");
                return;
            }
            v->result = ORB_SIG_OK;
            v->role = ORB_KEY_RELEASE;
            memcpy(v->key_id, keys[i].id, 32);
            mbedtls_pk_free(&pk);
            accepted = 1;
            break;
        }
    }
    if (accepted) {
        return; /* why stays "" */
    }
    if (saw_block) {
        verdict(v, ORB_SIG_UNTRUSTED, "signed by a release key this orb does not trust");
    } else {
        verdict(v, ORB_SIG_UNSIGNED, "the image carries no signature block");
    }
}

/* ---- app: the .orbapp signature trailer (docs/signing.md §3) -------------- */

/* record header: role u8, alg u8, sig_len u16, key_id[32] */
#define REC_HDR_BYTES 36

static orb_sig_result_t app_damaged(orb_sig_verdict_t *v, const char *why)
{
    verdict(v, ORB_SIG_DAMAGED, why);
    return ORB_SIG_DAMAGED;
}

static void app_check_unlocked(orb_sig_read_fn rd, void *ctx, size_t file_len,
                               const char *slug, const char *version,
                               const orb_trusted_key_t *keys, size_t nkeys, orb_sig_verdict_t *v)
{
    size_t body_len, off, i, msg_len;
    uint8_t footer[16];
    uint8_t hdr[ORBAPP_HDR_BYTES];
    char hdr_slug[ORBAPP_SLUG_FIELD], hdr_ver[ORBAPP_VER_FIELD];
    uint32_t block_len, want_crc;
    uint8_t count, role;
    int alg, accepted = 0;
    orb_sig_result_t r;
    static const char prelude[] = "orbapp-sig-v1\n";
    static const char paid_prelude[] = "orbapp-paid-v1\n";   /* M1f, docs/signing.md §3 */
    int paid = 0;
    uint8_t *msg = s_buf; /* 14 + slug + ver + 64 + 2, all far below 4 KB */
    size_t slug_len, ver_len;

    memset(v, 0, sizeof(*v));
    v->body_len = file_len;
    if (slug == NULL || version == NULL) {
        app_damaged(v, "the caller named no slug or version to check against");
        return;
    }
    slug_len = bounded_len(slug, 128);
    ver_len = bounded_len(version, 64);
    if (slug_len >= 128 || ver_len >= 64) {
        app_damaged(v, "the slug or version does not fit the signed message");
        return;
    }
    if (file_len < sizeof(footer)) {
        v->result = ORB_SIG_UNSIGNED;
        return;
    }
    r = read_at(rd, ctx, file_len, file_len - sizeof(footer), footer, sizeof(footer));
    if (r != ORB_SIG_OK) {
        verdict(v, r, "the reader could not deliver the file");
        return;
    }
    if (memcmp(footer + 8, TRAILER_MAGIC, 8) != 0) {
        v->result = ORB_SIG_UNSIGNED; /* no trailer: the whole file is the body */
        return;
    }
    block_len = le32(footer);
    want_crc = le32(footer + 4);
    if (block_len < TRAILER_MIN || block_len > TRAILER_MAX || (size_t) block_len > file_len) {
        app_damaged(v, "the trailer's block_len is not a trailer length");
        return;
    }
    r = read_at(rd, ctx, file_len, file_len - block_len, s_trailer, block_len);
    if (r != ORB_SIG_OK) {
        verdict(v, r, "the reader could not deliver the file");
        return;
    }
    if (crc32_zlib(s_trailer, block_len - 16) != (int) want_crc) {
        app_damaged(v, "the trailer's checksum does not match its bytes");
        return;
    }
    count = s_trailer[0];
    if (count < 1 || count > 4 || s_trailer[1] || s_trailer[2] || s_trailer[3]) {
        app_damaged(v, "the trailer's header is malformed");
        return;
    }
    body_len = file_len - block_len;
    v->body_len = body_len;
    /* walk the records once, shape first: every role/alg/sig_len pair fills
     * exactly, and the records fill the trailer exactly. */
    {
        size_t recs_end = 4;
        for (i = 0; i < count; i++) {
            uint16_t sig_len;
            if (recs_end + REC_HDR_BYTES > (size_t) block_len - 16) {
                app_damaged(v, "the records do not fill the trailer");
                return;
            }
            role = s_trailer[recs_end];
            alg = s_trailer[recs_end + 1];
            sig_len = le16(s_trailer + recs_end + 2);
            if (!((role == 1 && alg == 1 && sig_len == 384) ||
                  (role == 2 && alg == 2 && sig_len == 64))) {
                app_damaged(v, "a signature record is malformed (role, alg or sig_len)");
                return;
            }
            if ((size_t) sig_len > (size_t) block_len - 16 - recs_end - REC_HDR_BYTES) {
                app_damaged(v, "the records do not fill the trailer");
                return;
            }
            recs_end += REC_HDR_BYTES + sig_len;
        }
        if (recs_end + 16 != block_len) {
            app_damaged(v, "the records do not fill the trailer");
            return;
        }
    }
    /* docs/signing.md §3: the signed message carries the slug and version read
     * FROM THE BODY'S OWN HEADER. A caller claiming anything else is pointing
     * a good signature at a different app: tampered. A body that is not an
     * .orbapp at all cannot carry a signature's identity: damaged. */
    if (body_len < ORBAPP_HDR_BYTES ||
        read_at(rd, ctx, file_len, 0, hdr, sizeof(hdr)) != ORB_SIG_OK) {
        app_damaged(v, "the body is too short to hold an app header");
        return;
    }
    if (le32(hdr) != ORBAPP_MAGIC || le32(hdr + 4) != ORBAPP_FORMAT) {
        app_damaged(v, "the body holds no .orbapp header");
        return;
    }
    if (hdr_field(hdr, ORBAPP_SLUG_OFF, ORBAPP_SLUG_FIELD, hdr_slug) != 0 ||
        hdr_field(hdr, ORBAPP_VER_OFF, ORBAPP_VER_FIELD, hdr_ver) != 0) {
        app_damaged(v, "the header's slug or version is not a plain string");
        return;
    }
    if (strlen(hdr_slug) != slug_len || memcmp(hdr_slug, slug, slug_len) != 0 ||
        strlen(hdr_ver) != ver_len || memcmp(hdr_ver, version, ver_len) != 0) {
        verdict(v, ORB_SIG_TAMPERED, "the claimed identity is not the header's own");
        return;
    }
    slug = hdr_slug;
    version = hdr_ver;
    slug_len = strlen(hdr_slug);
    ver_len = strlen(hdr_ver);
    /* the signed message: prelude, the header's own slug and version, and the
     * body's digest — then its SHA-256 is what the signature covers. */
    r = stream_sha256(rd, ctx, file_len, 0, body_len, s_hash);
    if (r != ORB_SIG_OK) {
        verdict(v, r, "the reader could not deliver the file");
        return;
    }
    hex_lower(s_hash, 32, s_hex);
    /* M1f: the same record may sign the paid message instead (docs/signing.md §3).
     * Both messages share everything after the prelude, so the tail is laid down
     * once after the longer prelude's room and each hash takes its own prelude. */
    r = ORB_SIG_OK;
    for (int pass = 0; pass < 2 && r == ORB_SIG_OK; pass++) {
        const char *pre = pass ? paid_prelude : prelude;
        const size_t pre_len = pass ? sizeof(paid_prelude) - 1 : sizeof(prelude) - 1;
        msg_len = 0;
        memcpy(msg + msg_len, pre, pre_len);
        msg_len += pre_len;
        memcpy(msg + msg_len, slug, slug_len);
        msg_len += slug_len;
        msg[msg_len++] = '\n';
        memcpy(msg + msg_len, version, ver_len);
        msg_len += ver_len;
        msg[msg_len++] = '\n';
        memcpy(msg + msg_len, s_hex, 64);
        msg_len += 64;
        msg[msg_len++] = '\n';
        mbedtls_sha256_context sha;
        mbedtls_sha256_init(&sha);
        if (mbedtls_sha256_starts(&sha, 0) != 0 ||
            mbedtls_sha256_update(&sha, msg, msg_len) != 0 ||
            mbedtls_sha256_finish(&sha, pass ? s_hash_paid : s_hash) != 0) {
            r = ORB_SIG_NOMEM;
        }
        mbedtls_sha256_free(&sha);
    }
    if (r != ORB_SIG_OK) {
        verdict(v, r, "the signature of the app could not be computed");
        return;
    }
    /* the records end exactly at the footer (checked above), so stop there: the footer
     * is not a record, and reading it as one would compare a key id past the trailer */
    for (off = 4; off + 16 < block_len;) {
        uint16_t sig_len = le16(s_trailer + off + 2);
        const uint8_t *rec = s_trailer + off;
        role = rec[0];
        off += REC_HDR_BYTES;
        for (i = 0; i < nkeys; i++) {
            if ((int) keys[i].role != (int) role || memcmp(keys[i].id, rec + 4, 32) != 0) {
                continue; /* a record is trusted only by a key OF ITS ROLE */
            }
            int ok;
            if (role == 1) {
                mbedtls_pk_context pk;
                uint8_t n_be[384];
                uint32_t key_e = 0;
                if (load_rsa(&keys[i], &pk, n_be, &key_e) != 0) {
                    verdict(v, ORB_SIG_NOMEM, "a trusted key would not parse");
                    return;
                }
                ok = verify_rsa_pss(&pk, s_hash, s_trailer + off);
                mbedtls_pk_free(&pk);
            } else {
                ok = verify_p256(&keys[i], s_hash, s_trailer + off) == 0;
                /* M1f: an app-role record that does not sign the free message may
                 * sign the paid one; only a record that signs neither is tampered. */
                if (!ok && verify_p256(&keys[i], s_hash_paid, s_trailer + off) == 0) {
                    ok = 1;
                    paid = 1;
                }
            }
            if (!ok) {
                verdict(v, ORB_SIG_TAMPERED, "the signature does not match the app");
                return; /* a trusted record may never fail */
            }
            if (!accepted) {
                v->role = (int) role;
                memcpy(v->key_id, keys[i].id, 32);
                accepted = 1;
            }
        }
        off += sig_len;
    }
    if (!accepted) {
        v->result = ORB_SIG_UNSIGNED; /* no record from a trusted key of its role */
    } else {
        v->paid = paid;               /* any trusted app record over the paid message */
    }
}

/* M1f: one detached P-256 signature over `msg` by the trusted key of `role` whose id
 * is `key_id` (a licence, docs/signing.md §6). */
orb_sig_result_t orb_sig_p256_check(int role, const uint8_t key_id[32], const uint8_t *msg,
                                    size_t msg_len, const uint8_t rs[64],
                                    const orb_trusted_key_t *keys, size_t nkeys)
{
    uint8_t hash[32];
    mbedtls_sha256_context sha;
    int found = -1;
    if (role != 2 || key_id == NULL || msg == NULL || rs == NULL) {
        return ORB_SIG_UNTRUSTED;      /* only the app role signs licences */
    }
    for (size_t i = 0; i < nkeys; i++) {
        if ((int) keys[i].role == role && memcmp(keys[i].id, key_id, 32) == 0) {
            found = (int) i;
            break;
        }
    }
    if (found < 0) {
        return ORB_SIG_UNTRUSTED;
    }
    mbedtls_sha256_init(&sha);
    if (mbedtls_sha256_starts(&sha, 0) != 0 || mbedtls_sha256_update(&sha, msg, msg_len) != 0 ||
        mbedtls_sha256_finish(&sha, hash) != 0) {
        mbedtls_sha256_free(&sha);
        return ORB_SIG_NOMEM;
    }
    mbedtls_sha256_free(&sha);
    return verify_p256(&keys[found], hash, rs) == 0 ? ORB_SIG_OK : ORB_SIG_TAMPERED;
}

void orb_sig_fw_check(orb_sig_read_fn rd, void *ctx, size_t file_len,
                      const orb_trusted_key_t *keys, size_t nkeys, orb_sig_verdict_t *v)
{
    sig_lock();
    fw_check_unlocked(rd, ctx, file_len, keys, nkeys, v);
    sig_unlock();
}

void orb_sig_app_check(orb_sig_read_fn rd, void *ctx, size_t file_len,
                       const char *slug, const char *version,
                       const orb_trusted_key_t *keys, size_t nkeys, orb_sig_verdict_t *v)
{
    sig_lock();
    app_check_unlocked(rd, ctx, file_len, slug, version, keys, nkeys, v);
    sig_unlock();
}
