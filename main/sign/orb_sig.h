/* orb_sig.h — the signature checker (docs/signing.md §2 and §3; K1, ruling 53).
 *
 * Two checks, one contract:
 *   orb_sig_fw_check  — a firmware app image against an ESP-IDF Secure Boot V2
 *                       signature sector, trusted against the compiled-in
 *                       release keys (main/sign/orb_trusted_keys.h);
 *   orb_sig_app_check — an .orbapp's signature trailer, trusted against the
 *                       compiled-in app and release keys.
 *
 * Everything reaches the file through one bounded reader, so the same code runs
 * over a flash mmap, a staging partition or a host file: tools/host_sig_driver.c
 * compiles this exact file against IDF's mbedTLS and tools/host_sig_test.py
 * holds it to every hostile case. The Python twin (tools/orbsign.py verify-*)
 * is the reference implementation of the same rules.
 *
 * Static scratch only: one check at a time, no malloc of attacker-sized
 * amounts, every offset checked against file_len before any read.
 */
#ifndef ORB_SIG_H
#define ORB_SIG_H

#include <stddef.h>
#include <stdint.h>

#include "orb_trusted_keys.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef int (*orb_sig_read_fn)(void *ctx, size_t off, void *dst, size_t n);  /* 0 = read exactly n */

typedef enum {
    ORB_SIG_OK = 0,        /* firmware: a trusted block verified; app: SIGNED */
    ORB_SIG_UNSIGNED,      /* app: no trailer or no record from a trusted key */
    ORB_SIG_UNTRUSTED,     /* firmware: no block from a trusted release key */
    ORB_SIG_DAMAGED,       /* malformed trailer / block with magic but bad CRC */
    ORB_SIG_TAMPERED,      /* a trusted key's record or block does not verify */
    ORB_SIG_MALFORMED,     /* firmware: not an image, or not exactly the signed length */
    ORB_SIG_IO,            /* the reader failed */
    ORB_SIG_NOMEM,
} orb_sig_result_t;

typedef struct {
    orb_sig_result_t result;
    int      role;          /* ORB_KEY_* of the verifying key, 0 if none */
    uint8_t  key_id[32];    /* the verifying key's id, zero if none */
    size_t   body_len;      /* app: bytes before the trailer; firmware: signed length */
    int      paid;          /* app, OK only: a trusted app record signs the paid message (M1f) */
    char     why[112];      /* one sentence for the owner, "" on OK; never echoes file bytes */
} orb_sig_verdict_t;

/* image_len as the bootloader reads it: header, segments, the appended SHA when
 * the header says so, and the padded checksum block last. 0 ok, -1 malformed
 * (why filled, when whysz > 0). Never reads past file_len. */
int  orb_sig_fw_image_len(orb_sig_read_fn rd, void *ctx, size_t file_len, size_t *image_len,
                          char *why, size_t whysz);

/* esp_app_desc_t.version from the image (descriptor at file offset 32, magic
 * 0xABCD5432 checked): 0 on success with out[32] NUL-terminated, -1 when the
 * image, the descriptor or the field is not what a version field must be. */
int  orb_sig_fw_version(orb_sig_read_fn rd, void *ctx, size_t file_len, char out[32]);

void orb_sig_fw_check(orb_sig_read_fn rd, void *ctx, size_t file_len,
                      const orb_trusted_key_t *keys, size_t nkeys, orb_sig_verdict_t *v);

/* slug and version are what the body's own header names (the caller read them
 * with the container reader); the signed message binds exactly those bytes. */
void orb_sig_app_check(orb_sig_read_fn rd, void *ctx, size_t file_len,
                       const char *slug, const char *version,
                       const orb_trusted_key_t *keys, size_t nkeys, orb_sig_verdict_t *v);

/* M1f (docs/signing.md §6): a detached ECDSA P-256 signature `rs` over `msg` by the
 * trusted key of `role` (only 2, app, is accepted) whose id is `key_id`. OK, UNTRUSTED
 * (no such key of that role, or a role other than app), TAMPERED, or NOMEM. Not locked:
 * it touches no static scratch. */
orb_sig_result_t orb_sig_p256_check(int role, const uint8_t key_id[32], const uint8_t *msg,
                                    size_t msg_len, const uint8_t rs[64],
                                    const orb_trusted_key_t *keys, size_t nkeys);

const char *orb_sig_result_name(orb_sig_result_t r);   /* "ok","unsigned","untrusted",... */

#ifdef __cplusplus
}
#endif

#endif /* ORB_SIG_H */
