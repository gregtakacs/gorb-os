/* orb_cardenc.c — a paid app's file on the card, encrypted to this orb (M1f). See orb_cardenc.h. */
#include "orb_cardenc.h"

#include <stdlib.h>
#include <string.h>

#include "mbedtls/gcm.h"
#include "orb_crypto.h"

#ifdef ESP_PLATFORM
#include "esp_heap_caps.h"
static void *gcm_alloc(void) { return heap_caps_calloc(1, sizeof(mbedtls_gcm_context), MALLOC_CAP_SPIRAM); }
static void gcm_dealloc(void *p) { heap_caps_free(p); }
#else
static void *gcm_alloc(void) { return calloc(1, sizeof(mbedtls_gcm_context)); }
static void gcm_dealloc(void *p) { free(p); }
#endif

static const char CARD_KEY_LABEL[] = "gorb-os card key v1";

static void put_le32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t) v; p[1] = (uint8_t) (v >> 8); p[2] = (uint8_t) (v >> 16); p[3] = (uint8_t) (v >> 24);
}

static uint32_t get_le32(const uint8_t *p)
{
    return (uint32_t) p[0] | (uint32_t) p[1] << 8 | (uint32_t) p[2] << 16 | (uint32_t) p[3] << 24;
}

bool orb_enc_is_sealed(const uint8_t first8[8])
{
    return first8 != NULL && memcmp(first8, ORB_ENC_MAGIC, 8) == 0;
}

void orb_enc_orb_key(const uint8_t mac[6], uint8_t k_orb[32])
{
    orb_hmac_sha256((const uint8_t *) CARD_KEY_LABEL, sizeof CARD_KEY_LABEL - 1, mac, 6, k_orb);
}

uint64_t orb_enc_file_len(uint32_t plain_len)
{
    if (plain_len == 0) return 0;
    const uint64_t n = ((uint64_t) plain_len + ORB_ENC_CHUNK - 1) / ORB_ENC_CHUNK;
    return ORB_ENC_HDR + (uint64_t) plain_len + n * ORB_ENC_TAG;
}

uint64_t orb_enc_chunk_off(uint32_t i)
{
    return ORB_ENC_HDR + (uint64_t) i * (ORB_ENC_CHUNK + ORB_ENC_TAG);
}

uint32_t orb_enc_chunk_len(const orb_enc_t *e, uint32_t i)
{
    if (e == NULL || i >= e->n_chunks) return 0;
    if (i + 1 < e->n_chunks) return ORB_ENC_CHUNK;
    return e->plain_len - (e->n_chunks - 1) * ORB_ENC_CHUNK;
}

/* K_file and the kcv over it, for this slug and salt. */
static bool file_key(const uint8_t k_orb[32], const char *slug, const uint8_t salt[16],
                     uint8_t key[32], uint8_t kcv[8])
{
    static const char pre[] = "orbenc-v1\n";
    uint8_t mac[32];
    orb_hmac_ctx h;
    const size_t sl = slug ? strlen(slug) : 0;
    if (sl < 1 || sl > ORB_ENC_SLUG_MAX) return false;
    orb_hmac_init(&h, k_orb, 32);
    orb_hmac_update(&h, pre, sizeof pre - 1);
    orb_hmac_update(&h, slug, sl);
    orb_hmac_update(&h, "\n", 1);
    orb_hmac_update(&h, salt, 16);
    orb_hmac_final(&h, key);
    orb_hmac_sha256(key, 32, "kcv", 3, mac);
    memcpy(kcv, mac, 8);
    orb_wipe(mac, sizeof mac);
    return true;
}

static orb_enc_result_t gcm_ready(orb_enc_t *e)
{
    if (e->gcm) return ORB_ENC_OK;
    e->gcm = gcm_alloc();
    if (!e->gcm) return ORB_ENC_NOMEM;
    mbedtls_gcm_init((mbedtls_gcm_context *) e->gcm);
    if (mbedtls_gcm_setkey((mbedtls_gcm_context *) e->gcm, MBEDTLS_CIPHER_ID_AES, e->key, 256) != 0) {
        orb_enc_close(e);
        return ORB_ENC_NOMEM;
    }
    return ORB_ENC_OK;
}

static void chunk_iv_aad(const orb_enc_t *e, uint32_t i, uint8_t iv[12], uint8_t aad[ORB_ENC_HDR + 1])
{
    memcpy(iv, e->hdr + 32, 8);                    /* nonce_prefix */
    iv[8] = (uint8_t) (i >> 24); iv[9] = (uint8_t) (i >> 16); iv[10] = (uint8_t) (i >> 8); iv[11] = (uint8_t) i;
    memcpy(aad, e->hdr, ORB_ENC_HDR);
    aad[ORB_ENC_HDR] = (uint8_t) (i + 1 == e->n_chunks);
}

orb_enc_result_t orb_enc_begin(orb_enc_t *e, const uint8_t k_orb[32], const char *slug,
                               uint32_t plain_len, const uint8_t salt[16],
                               const uint8_t nonce_prefix[8], uint8_t hdr_out[ORB_ENC_HDR])
{
    uint8_t kcv[8];
    memset(e, 0, sizeof *e);
    if (plain_len == 0 || !file_key(k_orb, slug, salt, e->key, kcv)) return ORB_ENC_DAMAGED;
    memcpy(e->hdr, ORB_ENC_MAGIC, 8);
    e->hdr[8] = 1;
    e->hdr[9] = 12;
    put_le32(e->hdr + 12, plain_len);
    memcpy(e->hdr + 16, salt, 16);
    memcpy(e->hdr + 32, nonce_prefix, 8);
    memcpy(e->hdr + 40, kcv, 8);
    e->plain_len = plain_len;
    e->n_chunks = (uint32_t) (((uint64_t) plain_len + ORB_ENC_CHUNK - 1) / ORB_ENC_CHUNK);
    memcpy(hdr_out, e->hdr, ORB_ENC_HDR);
    return gcm_ready(e);
}

orb_enc_result_t orb_enc_seal_chunk(orb_enc_t *e, uint32_t i, const uint8_t *plain,
                                    uint8_t *ct_out, uint8_t tag_out[ORB_ENC_TAG])
{
    uint8_t iv[12], aad[ORB_ENC_HDR + 1];
    const uint32_t n = orb_enc_chunk_len(e, i);
    if (n == 0 || !e->gcm) return ORB_ENC_DAMAGED;
    chunk_iv_aad(e, i, iv, aad);
    if (mbedtls_gcm_crypt_and_tag((mbedtls_gcm_context *) e->gcm, MBEDTLS_GCM_ENCRYPT, n, iv, 12,
                                  aad, sizeof aad, plain, ct_out, ORB_ENC_TAG, tag_out) != 0)
        return ORB_ENC_NOMEM;
    return ORB_ENC_OK;
}

orb_enc_result_t orb_enc_open(orb_enc_t *e, const uint8_t k_orb[32], const char *slug,
                              const uint8_t hdr[ORB_ENC_HDR], uint64_t file_len,
                              uint32_t plain_max)
{
    uint8_t kcv[8];
    memset(e, 0, sizeof *e);
    if (!orb_enc_is_sealed(hdr) || hdr[8] != 1 || hdr[9] != 12 || hdr[10] || hdr[11])
        return ORB_ENC_DAMAGED;
    const uint32_t plain_len = get_le32(hdr + 12);
    if (plain_len == 0 || plain_len > plain_max || orb_enc_file_len(plain_len) != file_len)
        return ORB_ENC_DAMAGED;
    if (!file_key(k_orb, slug, hdr + 16, e->key, kcv)) return ORB_ENC_DAMAGED;
    if (!orb_ct_eq(kcv, hdr + 40, 8)) {
        orb_wipe(e->key, sizeof e->key);
        return ORB_ENC_OTHER_ORB;
    }
    memcpy(e->hdr, hdr, ORB_ENC_HDR);
    e->plain_len = plain_len;
    e->n_chunks = (uint32_t) (((uint64_t) plain_len + ORB_ENC_CHUNK - 1) / ORB_ENC_CHUNK);
    return gcm_ready(e);
}

orb_enc_result_t orb_enc_open_chunk(orb_enc_t *e, uint32_t i, const uint8_t *ct,
                                    const uint8_t tag[ORB_ENC_TAG], uint8_t *plain_out)
{
    uint8_t iv[12], aad[ORB_ENC_HDR + 1];
    const uint32_t n = orb_enc_chunk_len(e, i);
    if (n == 0 || !e->gcm) return ORB_ENC_DAMAGED;
    chunk_iv_aad(e, i, iv, aad);
    const int rc = mbedtls_gcm_auth_decrypt((mbedtls_gcm_context *) e->gcm, n, iv, 12, aad, sizeof aad,
                                            tag, ORB_ENC_TAG, ct, plain_out);
    if (rc == MBEDTLS_ERR_GCM_AUTH_FAILED) {
        memset(plain_out, 0, n);                   /* nothing unauthenticated leaves */
        return ORB_ENC_DAMAGED;
    }
    return rc == 0 ? ORB_ENC_OK : ORB_ENC_NOMEM;
}

void orb_enc_close(orb_enc_t *e)
{
    if (e == NULL) return;
    if (e->gcm) {
        mbedtls_gcm_free((mbedtls_gcm_context *) e->gcm);
        gcm_dealloc(e->gcm);
        e->gcm = NULL;
    }
    orb_wipe(e->key, sizeof e->key);
}

void orb_enc_reader_init(orb_enc_reader_t *r, orb_enc_t *e, orb_enc_read_fn rd, void *ctx,
                         uint8_t *ct, uint8_t *pt)
{
    r->e = e;
    r->rd = rd;
    r->ctx = ctx;
    r->ct = ct;
    r->pt = pt;
    r->cached = -1;
}

orb_enc_result_t orb_enc_pread(orb_enc_reader_t *r, uint64_t off, void *dst, size_t n)
{
    uint8_t *out = (uint8_t *) dst;
    if (off > r->e->plain_len || n > r->e->plain_len - off) return ORB_ENC_DAMAGED;
    while (n) {
        const uint32_t i = (uint32_t) (off / ORB_ENC_CHUNK);
        const uint32_t in = (uint32_t) (off % ORB_ENC_CHUNK);
        const uint32_t len = orb_enc_chunk_len(r->e, i);
        if (len == 0) return ORB_ENC_DAMAGED;      /* never spin on a chunk past the end */
        if (r->cached != (int64_t) i) {
            r->cached = -1;
            if (r->rd(r->ctx, orb_enc_chunk_off(i), r->ct, (size_t) len + ORB_ENC_TAG) != 0) return ORB_ENC_IO;
            const orb_enc_result_t er = orb_enc_open_chunk(r->e, i, r->ct, r->ct + len, r->pt);
            if (er != ORB_ENC_OK) return er;
            r->cached = i;
        }
        size_t take = len - in;
        if (take > n) take = n;
        memcpy(out, r->pt + in, take);
        out += take;
        off += take;
        n -= take;
    }
    return ORB_ENC_OK;
}
