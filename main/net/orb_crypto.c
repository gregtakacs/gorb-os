/* orb_crypto.c — see orb_crypto.h for what this is, and tools/host_crypto_test.py for the
 * suite that pins it. Compiled as is by the firmware and by the host suite, and by nothing
 * else: K2 calls no mbedTLS (docs/specs/k2-design.md §1). */
#include "orb_crypto.h"

#include <string.h>

/* ---- wiping and comparing, the two habits every caller inherits ------------------- */

void orb_wipe(void *p, size_t n)
{
    volatile uint8_t *q = (volatile uint8_t *)p;
    while (n--) *q++ = 0;
}

bool orb_ct_eq(const void *a, const void *b, size_t n)
{
    const uint8_t *x = (const uint8_t *)a;
    const uint8_t *y = (const uint8_t *)b;
    uint8_t r = 0;
    size_t i;
    for (i = 0; i < n; i++) r |= (uint8_t)(x[i] ^ y[i]);   /* every byte, whatever the answer */
    return r == 0;
}

bool orb_is_zero32(const uint8_t b[32])
{
    uint8_t r = 0;
    int i;
    for (i = 0; i < 32; i++) r |= b[i];
    return r == 0;
}

/* ---- lower-case hex, the wire's only spelling (design §1) ------------------------- */

static int hex_nib(int ch)   /* -1 for anything but 0-9 a-f; upper case is a refusal, not a fold */
{
    if (ch >= '0' && ch <= '9') return ch - '0';
    if (ch >= 'a' && ch <= 'f') return ch - 'a' + 10;
    if (ch >= 'A' && ch <= 'F') return -1;
    return -1;
}

int orb_hex_decode(const char *hex, size_t hexlen, uint8_t *out, size_t cap)
{
    size_t i;
    int hi, lo;
    if ((hexlen & 1u) != 0 || hexlen / 2 > cap) return -1;
    for (i = 0; i < hexlen; i += 2) {
        hi = hex_nib((unsigned char)hex[i]);
        lo = hex_nib((unsigned char)hex[i + 1]);
        if (hi < 0 || lo < 0) return -1;
        out[i / 2] = (uint8_t)((hi << 4) | lo);
    }
    return (int)(hexlen / 2);
}

void orb_hex_encode(const uint8_t *in, size_t n, char *out)
{
    static const char HEX[] = "0123456789abcdef";
    size_t i;
    for (i = 0; i < n; i++) {
        out[2 * i] = HEX[in[i] >> 4];
        out[2 * i + 1] = HEX[in[i] & 15u];
    }
    out[2 * n] = '\0';
}

/* ---- SHA-256 (FIPS 180-4), streaming: k2-3 hashes bodies chunk by chunk ----------- */

static const uint32_t SHA_K[64] = {
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2
};


static const uint32_t SHA_H0[8] = {
    0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19
};

#define ROR32(x, n) (((x) >> (n)) | ((x) << (32 - (n))))

static void sha_block(uint32_t h[8], const uint8_t blk[64])
{
    uint32_t w[16], a, b, c, d, e, f, g, hh, t1, t2, s0, s1, v;
    int i, r;

    for (i = 0; i < 16; i++)
        w[i] = ((uint32_t)blk[4 * i] << 24) | ((uint32_t)blk[4 * i + 1] << 16) |
               ((uint32_t)blk[4 * i + 2] << 8) | (uint32_t)blk[4 * i + 3];
    a = h[0]; b = h[1]; c = h[2]; d = h[3];
    e = h[4]; f = h[5]; g = h[6]; hh = h[7];

    for (r = 0; r < 64; r++) {
        if (r >= 16) {                        /* the schedule in a rolling 16-word window */
            v = w[(r + 1) & 15];              /* w[r-15] */
            s0 = ROR32(v, 7) ^ ROR32(v, 18) ^ (v >> 3);
            v = w[(r + 14) & 15];             /* w[r-2] */
            s1 = ROR32(v, 17) ^ ROR32(v, 19) ^ (v >> 10);
            w[r & 15] = w[r & 15] + s0 + w[(r + 9) & 15] + s1;
        }
        s0 = ROR32(a, 2) ^ ROR32(a, 13) ^ ROR32(a, 22);
        s1 = ROR32(e, 6) ^ ROR32(e, 11) ^ ROR32(e, 25);
        t1 = hh + s1 + ((e & f) ^ (~e & g)) + SHA_K[r] + w[r & 15];
        t2 = s0 + ((a & b) ^ (a & c) ^ (b & c));
        hh = g; g = f; f = e; e = d + t1;
        d = c; c = b; b = a; a = t1 + t2;
    }
    h[0] += a; h[1] += b; h[2] += c; h[3] += d;
    h[4] += e; h[5] += f; h[6] += g; h[7] += hh;
}

void orb_sha256_init(orb_sha256_ctx *c)
{
    memcpy(c->h, SHA_H0, sizeof SHA_H0);
    c->bits = 0;
    c->n = 0;
}

void orb_sha256_update(orb_sha256_ctx *c, const void *p, size_t n)
{
    const uint8_t *b = (const uint8_t *)p;
    size_t took;

    if (n == 0) return;                       /* p may be NULL with nothing to feed */
    c->bits += (uint64_t)n << 3;
    if (c->n != 0) {
        took = 64 - c->n;
        if (took > n) took = n;
        memcpy(c->buf + c->n, b, took);
        c->n += took;
        b += took;
        n -= took;
        if (c->n < 64) return;
        sha_block(c->h, c->buf);
        c->n = 0;
    }
    while (n >= 64) {
        sha_block(c->h, b);
        b += 64;
        n -= 64;
    }
    if (n != 0) {
        memcpy(c->buf, b, n);
        c->n = n;
    }
}

void orb_sha256_final(orb_sha256_ctx *c, uint8_t out[32])
{
    uint8_t pad[72];
    size_t m = c->n;
    size_t k = (m < 56) ? (56 - m) : (120 - m);   /* zeros up to the length field: 56 or 120 */
    size_t i;

    memset(pad, 0, sizeof pad);
    pad[0] = 0x80;
    for (i = 0; i < 8; i++)
        pad[k + i] = (uint8_t)(c->bits >> (56 - 8 * i));   /* the message length, big-endian */
    orb_sha256_update(c, pad, k + 8);
    for (i = 0; i < 8; i++) {
        out[4 * i] = (uint8_t)(c->h[i] >> 24);
        out[4 * i + 1] = (uint8_t)(c->h[i] >> 16);
        out[4 * i + 2] = (uint8_t)(c->h[i] >> 8);
        out[4 * i + 3] = (uint8_t)c->h[i];
    }
    orb_wipe(c, sizeof *c);
}

void orb_sha256(const void *p, size_t n, uint8_t out[32])
{
    orb_sha256_ctx c;
    orb_sha256_init(&c);
    orb_sha256_update(&c, p, n);
    orb_sha256_final(&c, out);
}

/* ---- HMAC-SHA256 (RFC 2104) ------------------------------------------------------- */

void orb_hmac_init(orb_hmac_ctx *c, const uint8_t *key, size_t klen)
{
    uint8_t k[64], pad[64];
    size_t i;

    memset(k, 0, sizeof k);
    if (klen > 64) {
        orb_sha256(key, klen, k);             /* a long key becomes its own hash, then pads */
    } else if (klen != 0) {
        memcpy(k, key, klen);
    }
    orb_sha256_init(&c->in);
    for (i = 0; i < 64; i++) pad[i] = (uint8_t)(k[i] ^ 0x36);
    orb_sha256_update(&c->in, pad, 64);
    for (i = 0; i < 64; i++) c->okey[i] = (uint8_t)(k[i] ^ 0x5c);
    orb_wipe(k, sizeof k);
    orb_wipe(pad, sizeof pad);
}

void orb_hmac_update(orb_hmac_ctx *c, const void *p, size_t n)
{
    orb_sha256_update(&c->in, p, n);
}

void orb_hmac_final(orb_hmac_ctx *c, uint8_t out[32])
{
    uint8_t inner[32];
    orb_sha256_ctx o;

    orb_sha256_final(&c->in, inner);
    orb_sha256_init(&o);
    orb_sha256_update(&o, c->okey, 64);
    orb_sha256_update(&o, inner, 32);
    orb_sha256_final(&o, out);
    orb_wipe(inner, sizeof inner);
    orb_wipe(c, sizeof *c);
}

void orb_hmac_sha256(const uint8_t *key, size_t klen, const void *msg, size_t mlen, uint8_t out[32])
{
    orb_hmac_ctx c;
    orb_hmac_init(&c, key, klen);
    orb_hmac_update(&c, msg, mlen);
    orb_hmac_final(&c, out);
}

/* ---- X25519 (RFC 7748) ------------------------------------------------------------
 * The field is p = 2^255 - 19, held as 16 limbs of 16 bits in int64_t: the TweetNaCl
 * layout (public domain, a fine model for this), written out fresh so the file stays
 * legible and the stack budget stays in view. int64 products of two 16-bit limbs never
 * overflow, so there is no need for __int128 and no compiler that lacks it.
 *
 * The ladder is the one RFC 7748 §5 gives, with a24 = 121665: every step is the same
 * arithmetic whatever the secret bit is, and the only reaction to a bit is a conditional
 * swap of two field elements. No branch, index or table lookup anywhere depends on a
 * secret bit. The ladder keeps ten field elements: five for the state (the constant u,
 * and the two points) and four temps for the step, plus one carry array inside the
 * multiply; that is under 1.4 KB of frame, and tools/host_crypto_test.py checks it with
 * gcc -fstack-usage, because the httpd task that pairs may run on 4 KB. */

typedef int64_t gf[16];

/* Move every limb into [0, 2^16), folding the carry past the top limb back into limb 0
 * times 38 (2^256 = 38 mod p). The bias by 2^16 makes the shift a floor for a limb that
 * went slightly negative, and means the amount a limb gave up is c - 1, not c. */
static void car25519(gf o)
{
    int64_t c;
    int i;
    for (i = 0; i < 16; i++) {
        o[i] += (1LL << 16);
        c = o[i] >> 16;
        o[i] -= c * 65536;                   /* c * 2^16, as a product: a limb can be negative
                                              * here, and shifting one left is undefined */
        c -= 1;
        if (i == 15) o[0] += 38 * c; else o[i + 1] += c;
    }
}

/* swap != 0: exchange a and b. Constant time: the mask is the only thing the bit touches. */
static void cswap25519(gf a, gf b, int64_t swap)
{
    int64_t mask = ~(swap - 1);               /* 0, or all ones */
    int i;
    for (i = 0; i < 16; i++) {
        int64_t t = mask & (a[i] ^ b[i]);
        a[i] ^= t;
        b[i] ^= t;
    }
}

static void fadd(gf r, const gf a, const gf b)
{
    int i;
    for (i = 0; i < 16; i++) r[i] = a[i] + b[i];
}

static void fsub(gf r, const gf a, const gf b)
{
    int i;
    for (i = 0; i < 16; i++) r[i] = a[i] - b[i];
}

/* r = a * b. Products land in one limb array, with everything at 2^256 and above folded
 * back down by 38 as it arrives. Two carry passes then leave the limbs in range. */
static void fmul(gf r, const gf a, const gf b)
{
    int64_t t[16];
    int i, j;
    for (i = 0; i < 16; i++) t[i] = 0;
    for (i = 0; i < 16; i++) {
        for (j = 0; j < 16; j++) {            /* every limb, always: no branch on the value */
            int k = i + j;
            int64_t p = a[i] * b[j];
            if (k >= 16) t[k - 16] += 38 * p; else t[k] += p;
        }
    }
    for (i = 0; i < 16; i++) r[i] = t[i];
    car25519(r);
    car25519(r);
}

/* r = a * m for a small public m (the ladder's 121665, and the doubling's 4). */
static void fmul_small(gf r, const gf a, int64_t m)
{
    int i;
    for (i = 0; i < 16; i++) r[i] = a[i] * m;
    car25519(r);
    car25519(r);
}

/* Canonical bytes: reduce into [0, p) and write little-endian. Carries first, then p is
 * subtracted and kept only when the difference did not borrow, twice over so a limb left
 * marginal by the last fold is still put right. */
static void fpack(uint8_t o[32], const gf n)
{
    gf t, m;
    int64_t borrow = 0;
    int i, round;
    for (i = 0; i < 16; i++) t[i] = n[i];
    car25519(t);
    car25519(t);
    car25519(t);
    for (round = 0; round < 2; round++) {
        borrow = 0;
        for (i = 0; i < 16; i++) {
            int64_t pi = (i == 0) ? 0xffed : (i == 15 ? 0x7fff : 0xffff);
            m[i] = t[i] - pi - borrow;
            borrow = (m[i] >> 63) & 1;
            m[i] &= 0xffff;
        }
        cswap25519(t, m, borrow ^ 1);         /* keep the difference when it did not borrow */
    }
    for (i = 0; i < 16; i++) {
        o[2 * i] = (uint8_t)(t[i] & 0xff);
        o[2 * i + 1] = (uint8_t)((t[i] >> 8) & 0xff);
    }
}

/* o = i^(p-2), by the square-and-multiply chain over p-2 = 2^255 - 21: every bit of that
 * exponent is set except bit 2 and bit 4, so the loop skips the multiply there. c is a field
 * element the caller lends: the ladder's own temp, so the inversion costs no stack. */
static void finv(gf o, const gf i, gf c)
{
    int a;
    int skip;
    for (a = 0; a < 16; a++) c[a] = i[a];
    for (a = 253; a >= 0; a--) {
        fmul(c, c, c);
        skip = (a == 2 || a == 4);
        if (!skip) fmul(c, c, i);
    }
    for (a = 0; a < 16; a++) o[a] = c[a];
}

/* unpack with the u-coordinate's top bit masked, as RFC 7748 says to read a public key */
static void funpack_u(gf r, const uint8_t b[32])
{
    int i;
    for (i = 0; i < 15; i++) r[i] = (int64_t)b[2 * i] | ((int64_t)b[2 * i + 1] << 8);
    r[15] = (int64_t)b[30] | ((int64_t)(b[31] & 0x7f) << 8);
}

/* One ladder step for the bit k_t, exactly RFC 7748's always-form (the a24 version in §5's
 * text): the pair is crossed only by a conditional swap, and the crossing the previous bit
 * left behind is undone first. Three field temps carry the products, and the state's own slots
 * take the results: the whole ladder holds seven field elements, and u comes from its bytes
 * afresh each step because 128 bytes of a 4 KB task's stack are worth more than 16 loads. */
static void ladder_step(const uint8_t u[32], gf x2, gf z2, gf x3, gf z3,
                        gf t0, gf t1, gf t2, int64_t *swap, int k_t)
{
    *swap ^= k_t;
    cswap25519(x2, x3, *swap);
    cswap25519(z2, z3, *swap);
    *swap = k_t;

    fadd(t0, x2, z2);                    /* A = x2 + z2 */
    fsub(t1, x2, z2);                    /* B = x2 - z2 */
    fadd(t2, x3, z3);                    /* C = x3 + z3 */
    fmul(t2, t2, t1);                    /* CB = C * B */
    fsub(t1, x3, z3);                    /* D = x3 - z3 */
    fmul(t1, t1, t0);                    /* DA = D * A */
    fsub(t0, t1, t2);                    /* DA - CB */
    fmul(t0, t0, t0);
    fadd(t1, t1, t2);                    /* DA + CB */
    fmul(x3, t1, t1);                    /* x3' = (DA + CB)^2 */
    funpack_u(t1, u);                    /* u again, now that CB is spent */
    fmul(z3, t0, t1);                    /* z3' = u * (DA - CB)^2 */

    fsub(t2, x2, z2);                    /* B again: the two halves of the step read the same */
    fmul(t2, t2, t2);                    /*   pair, so the differential double pays for it */
    fadd(t1, x2, z2);                    /* A */
    fmul(t1, t1, t1);                    /* AA = A^2, BB = B^2 */
    fsub(t0, t1, t2);                    /* E = AA - BB */
    fmul(x2, t1, t2);                    /* x2' = AA * BB, before z2 moves under it */
    fmul_small(t2, t0, 121665);          /* a24 * E, with a24 = (486662 - 2) / 4 */
    fadd(t2, t2, t1);                    /* AA + a24 * E */
    fmul(z2, t2, t0);                    /* z2' = E * (AA + a24 * E) */
}

/* decodeScalar25519, read one bit at a time and never written back: the low three bits of
 * byte 0 go, the top bit of byte 31 goes and the one under it is set. The branches are on the
 * bit's position, which is public, so the shape of the run does not depend on the key. */
static int scalar_bit(const uint8_t k[32], int t)
{
    uint8_t b = k[t >> 3];
    if ((t >> 3) == 0) b &= 248;
    if (t >= 248) b = (uint8_t)((b & 0x7f) | 0x40);
    return (b >> (t & 7)) & 1;
}

static void x25519_ladder(uint8_t out[32], const uint8_t scalar[32], const uint8_t u[32])
{
    gf x2, z2, x3, z3, t0, t1, t2;
    int64_t swap = 0;
    int t;

    memset(x2, 0, sizeof x2);
    x2[0] = 1;                           /* the point at infinity */
    memset(z2, 0, sizeof z2);
    funpack_u(x3, u);                    /* the base point, and z3 = 1 */
    memset(z3, 0, sizeof z3);
    z3[0] = 1;

    for (t = 254; t >= 0; t--)
        ladder_step(u, x2, z2, x3, z3, t0, t1, t2, &swap, scalar_bit(scalar, t));

    cswap25519(x2, x3, swap);            /* the last bit may have left the pair crossed: it */
    cswap25519(z2, z3, swap);            /* is always 0 of a clamped scalar, so this is tidy */

    finv(t0, z2, t1);
    fmul(t2, x2, t0);
    fpack(out, t2);

    orb_wipe(x2, sizeof x2);
    orb_wipe(z2, sizeof z2);
    orb_wipe(x3, sizeof x3);
    orb_wipe(z3, sizeof z3);
    orb_wipe(t0, sizeof t0);
    orb_wipe(t1, sizeof t1);
    orb_wipe(t2, sizeof t2);
}

void orb_x25519(uint8_t out[32], const uint8_t scalar[32], const uint8_t u[32])
{
    x25519_ladder(out, scalar, u);
}

void orb_x25519_base(uint8_t out[32], const uint8_t scalar[32])
{
    uint8_t nine[32];
    memset(nine, 0, sizeof nine);
    nine[0] = 9;
    x25519_ladder(out, scalar, nine);
}
