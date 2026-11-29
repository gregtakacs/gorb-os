/* orb_cardenc.h — a paid app's file on the card, encrypted to this orb (M1f;
 * docs/specs/m1f-licence-design.md §3).
 *
 *   K_orb  = HMAC-SHA256("gorb-os card key v1", base MAC)
 *   K_file = HMAC-SHA256(K_orb, "orbenc-v1\n" + slug + "\n" + salt)
 *   kcv    = HMAC-SHA256(K_file, "kcv")[0:8]
 *
 *   file   := header(48) chunk{n}
 *   header := "ORBENC01" ver:u8(=1) chunk_log2:u8(=12) reserved:u16(=0)
 *             plain_len:u32 salt[16] nonce_prefix[8] kcv[8]
 *   chunk  := AES-256-GCM(K_file, nonce_prefix || be32(i), aad = header || u8 last)
 *             of up to 4096 plaintext bytes, then its 16-byte tag
 *
 * Portable C: mbedTLS GCM and orb_crypto's HMAC, no IDF and no file system.
 * Every read goes through the caller's reader, so tools/host_cardenc_test.py
 * compiles this file verbatim and holds it to the hostile cases (H2, H17) and
 * to a Python twin built on another AES-GCM. Not a lockout: anyone who reads
 * this file and the orb's MAC can decrypt, which the owner ruling accepts.
 */
#ifndef ORB_CARDENC_H
#define ORB_CARDENC_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "mbedtls/gcm.h"

#ifdef __cplusplus
extern "C" {
#endif

#define ORB_ENC_MAGIC      "ORBENC01"
#define ORB_ENC_HDR        48u
#define ORB_ENC_CHUNK      4096u
#define ORB_ENC_TAG        16u
#define ORB_ENC_SLUG_MAX   31u

typedef enum {
    ORB_ENC_OK = 0,
    ORB_ENC_OTHER_ORB,     /* the key check does not match: made for another orb (or app) */
    ORB_ENC_DAMAGED,       /* a header rule, the size, or a chunk's tag */
    ORB_ENC_IO,            /* the caller's reader failed */
    ORB_ENC_NOMEM,
} orb_enc_result_t;

typedef struct {
    uint8_t  key[32];      /* K_file */
    uint8_t  hdr[ORB_ENC_HDR];
    uint32_t plain_len;
    uint32_t n_chunks;
    bool     gcm_on;       /* gcm holds a key */
    mbedtls_gcm_context gcm; /* embedded: no allocation; the orb keeps an orb_enc_t in PSRAM */
} orb_enc_t;

/* True when the first 8 bytes of a card file are the encrypted file's magic. */
bool orb_enc_is_sealed(const uint8_t first8[8]);

/* K_orb from the 6-byte base MAC. */
void orb_enc_orb_key(const uint8_t mac[6], uint8_t k_orb[32]);

/* The encrypted file's size for plain_len bytes (0 for plain_len 0). */
uint64_t orb_enc_file_len(uint32_t plain_len);

/* Where chunk i starts in the file, and how many plaintext bytes it holds. */
uint64_t orb_enc_chunk_off(uint32_t i);
uint32_t orb_enc_chunk_len(const orb_enc_t *e, uint32_t i);

/* Writer: fill e and hdr_out for a new file of plain_len (1..) bytes. salt and
 * nonce_prefix are the caller's fresh random bytes. */
orb_enc_result_t orb_enc_begin(orb_enc_t *e, const uint8_t k_orb[32], const char *slug,
                               uint32_t plain_len, const uint8_t salt[16],
                               const uint8_t nonce_prefix[8], uint8_t hdr_out[ORB_ENC_HDR]);
/* Encrypt chunk i: plain is orb_enc_chunk_len(e, i) bytes; ct_out the same, tag_out 16. */
orb_enc_result_t orb_enc_seal_chunk(orb_enc_t *e, uint32_t i, const uint8_t *plain,
                                    uint8_t *ct_out, uint8_t tag_out[ORB_ENC_TAG]);

/* Reader: check a header against this orb's key and the file's real size.
 * plain_max bounds plain_len (the app door's ceiling). */
orb_enc_result_t orb_enc_open(orb_enc_t *e, const uint8_t k_orb[32], const char *slug,
                              const uint8_t hdr[ORB_ENC_HDR], uint64_t file_len,
                              uint32_t plain_max);
/* Decrypt and authenticate chunk i (ct is orb_enc_chunk_len bytes). */
orb_enc_result_t orb_enc_open_chunk(orb_enc_t *e, uint32_t i, const uint8_t *ct,
                                    const uint8_t tag[ORB_ENC_TAG], uint8_t *plain_out);

/* Free the GCM context and wipe the key. Safe on a zeroed or closed e. */
void orb_enc_close(orb_enc_t *e);

/* A positioned reader over an encrypted file with a one-chunk cache: reads of
 * any offset and length decrypt and authenticate exactly the chunks they touch.
 * ct and pt are caller buffers of ORB_ENC_CHUNK + ORB_ENC_TAG and ORB_ENC_CHUNK. */
typedef int (*orb_enc_read_fn)(void *ctx, uint64_t off, void *dst, size_t n);   /* 0 = n read */
typedef struct {
    orb_enc_t      *e;
    orb_enc_read_fn rd;
    void           *ctx;
    uint8_t        *ct;
    uint8_t        *pt;
    int64_t         cached;      /* chunk index in pt, -1 none */
} orb_enc_reader_t;

void orb_enc_reader_init(orb_enc_reader_t *r, orb_enc_t *e, orb_enc_read_fn rd, void *ctx,
                         uint8_t *ct, uint8_t *pt);
orb_enc_result_t orb_enc_pread(orb_enc_reader_t *r, uint64_t off, void *dst, size_t n);

#ifdef __cplusplus
}
#endif

#endif /* ORB_CARDENC_H */
