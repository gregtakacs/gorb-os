#pragma once
/**
 * orb_crypto — the four primitives K2 signs with: SHA-256, HMAC-SHA256, X25519, and the
 * constant-time and hex helpers around them (docs/specs/k2-design.md §1, ruling 55).
 *
 * One portable C file, no ESP-IDF and no mbedTLS, compiled the same way by the firmware and
 * by tools/host_crypto_test.py on host gcc — the code that ships is the code tested against
 * the RFC vectors, which is the whole reason K2 has its own crypto. Streaming SHA and HMAC
 * because k2-3 hashes multi-megabyte upload bodies chunk by chunk; X25519 because every side
 * has it without a dependency (design §1) and any 32 bytes is a valid public key.
 *
 * The ladder is constant time: a conditional swap, never a branch or an index on secret bits,
 * and it runs on one httpd task's small stack, so no heap and under 1.5 KB of frame. Field
 * arithmetic is 16 x 16-bit limbs in int64_t, the TweetNaCl layout, written out fresh here.
 *
 * Hex is lower case on the wire, and the decoder refuses anything else (design §1).
 */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define ORB_SHA256_LEN 32

typedef struct {
    uint32_t h[8];      /* the chaining value */
    uint64_t bits;      /* bytes fed so far, in bits */
    uint8_t  buf[64];   /* the block being filled */
    size_t   n;         /* bytes in buf */
} orb_sha256_ctx;

void orb_sha256_init(orb_sha256_ctx *c);
void orb_sha256_update(orb_sha256_ctx *c, const void *p, size_t n);   /* n 0 with p NULL is fine */
void orb_sha256_final(orb_sha256_ctx *c, uint8_t out[32]);            /* wipes c */
void orb_sha256(const void *p, size_t n, uint8_t out[32]);

typedef struct {
    orb_sha256_ctx in;      /* the inner hash, running with ipad */
    uint8_t        okey[64];/* the key as it goes into the outer hash (opad'd) */
} orb_hmac_ctx;

void orb_hmac_init(orb_hmac_ctx *c, const uint8_t *key, size_t klen); /* klen 0 is fine; a key
                                                                       * over 64 B is hashed
                                                                       * to 32 B first */
void orb_hmac_update(orb_hmac_ctx *c, const void *p, size_t n);
void orb_hmac_final(orb_hmac_ctx *c, uint8_t out[32]);                /* wipes c */
void orb_hmac_sha256(const uint8_t *key, size_t klen, const void *msg, size_t mlen,
                     uint8_t out[32]);

/* X25519 (RFC 7748). The scalar is clamped as decodeScalar25519 and u's top bit masked, both
 * inside; an all-zero result (a static or refused key) comes out all zeros. */
void orb_x25519(uint8_t out[32], const uint8_t scalar[32], const uint8_t u[32]);
void orb_x25519_base(uint8_t out[32], const uint8_t scalar[32]);      /* u = 9 */

bool orb_ct_eq(const void *a, const void *b, size_t n);   /* constant time, no early exit */
bool orb_is_zero32(const uint8_t b[32]);                  /* constant time */
void orb_wipe(void *p, size_t n);                         /* volatile writes, not optimised out */

/* Lower-case hex only. Answers the number of bytes written, or -1 for an odd length, a non-hex
 * or an upper-case character, or more than cap bytes. */
int  orb_hex_decode(const char *hex, size_t hexlen, uint8_t *out, size_t cap);
void orb_hex_encode(const uint8_t *in, size_t n, char *out);          /* 2n chars and a NUL */

#ifdef __cplusplus
}
#endif
