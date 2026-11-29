/* orb_licence.h — paid-app licences, the pure half (M1f; docs/signing.md §6,
 * docs/specs/m1f-licence-design.md §1.2 and §2).
 *
 * Portable C on mbedTLS (SHA-256) and orb_sig (the P-256 check), no IDF and no
 * clock: tools/host_licence_test.py compiles this file verbatim against the
 * vectors in tests/fixtures/m1f/ and the Python reference (tools/orbsign.py).
 *
 *   - the strict base64url decoder the wire text goes through;
 *   - the licence's parse and signature check;
 *   - the one load decision (orb_lic_rule) the install and the boot both ask;
 *   - the withdrawal watermark, and the NVS key a slug's records live under.
 *
 * The orb never compares a licence with its own clock: `issued` is only ever
 * compared with another licence's `issued` through the watermark.
 */
#ifndef ORB_LICENCE_H
#define ORB_LICENCE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "orb_trusted_keys.h"

#ifdef __cplusplus
extern "C" {
#endif

#define ORB_LIC_FIXED      119u    /* every byte but the slug's               */
#define ORB_LIC_SLUG_MAX   31u
#define ORB_LIC_BYTES_MIN  (ORB_LIC_FIXED + 1u)
#define ORB_LIC_BYTES_MAX  (ORB_LIC_FIXED + ORB_LIC_SLUG_MAX)   /* 150 */
#define ORB_LIC_TEXT_MAX   200u    /* base64url of ORB_LIC_BYTES_MAX, unpadded */
#define ORB_LIC_HOLDER     16u

typedef enum {
    ORB_LIC_OK = 0,
    ORB_LIC_MALFORMED,     /* length, base64url, slug grammar */
    ORB_LIC_UNKNOWN,       /* ver or kind this build does not read */
    ORB_LIC_UNTRUSTED,     /* key id is no trusted app-role key */
    ORB_LIC_TAMPERED,      /* the trusted key's signature does not verify */
    ORB_LIC_NOMEM,
} orb_lic_result_t;

typedef struct {
    uint32_t issued;
    uint8_t  holder[ORB_LIC_HOLDER];
    char     slug[ORB_LIC_SLUG_MAX + 1];
    uint8_t  key_id[32];
} orb_licence_t;

/* Unpadded canonical base64url (RFC 4648 §5): only [A-Za-z0-9_-], no length that
 * leaves 6 stray bits, unused bits zero. False on anything else or past cap. */
bool orb_lic_b64url_decode(const char *text, size_t n, uint8_t *out, size_t cap, size_t *outlen);

/* The slug grammar a licence names: [a-z0-9_-]{1,31}. */
bool orb_lic_slug_ok(const char *s, size_t n);

/* 32 lower-case hex -> 16 bytes; false on anything else (an answer's `holder`). */
bool orb_lic_holder_hex(const char *s, size_t n, uint8_t out[ORB_LIC_HOLDER]);

/* Structure only: length, ver, kind, slug. l filled on OK. */
orb_lic_result_t orb_lic_parse(const uint8_t *raw, size_t n, orb_licence_t *l);

/* Structure, then the signature by a trusted app-role key. */
orb_lic_result_t orb_lic_verify(const uint8_t *raw, size_t n, orb_licence_t *l,
                                const orb_trusted_key_t *keys, size_t nkeys);

const char *orb_lic_result_name(orb_lic_result_t r);  /* "ok","malformed",... */

/* What the install and the boot do with a paid row (design §2.3, §2.5). */
typedef enum {
    ORB_LIC_RUN = 0,       /* the licence is good for this orb now */
    ORB_LIC_NO_LINK,       /* the orb has no holder: not linked */
    ORB_LIC_NONE,          /* no licence for this slug */
    ORB_LIC_BAD,           /* a stored licence that does not verify or names another app */
    ORB_LIC_OTHER,         /* the licence names another account */
    ORB_LIC_WITHDRAWN,     /* issued at or below the slug's watermark */
} orb_lic_rule_t;

typedef struct {
    bool            have_holder;
    uint8_t         holder[ORB_LIC_HOLDER];
    bool            have_lic;           /* a stored licence record exists */
    orb_lic_result_t verdict;           /* orb_lic_verify over it */
    orb_licence_t   lic;                /* filled when verdict is OK */
    bool            have_mark;
    uint32_t        mark;               /* refuse issued <= mark */
} orb_lic_state_t;

/* The one decision, for the container's own slug. Checked in the order the words
 * a person can act on come first: not linked, nothing, bad, another account,
 * withdrawn. */
orb_lic_rule_t orb_lic_rule(const char *slug, const orb_lic_state_t *st);

/* The watermark a withdrawal leaves: the higher of the old mark and the issued of
 * the licence being withdrawn. *out_have false when neither exists (nothing to
 * remember). */
uint32_t orb_lic_withdraw_mark(bool have_mark, uint32_t mark, bool have_lic, uint32_t issued,
                               bool *out_have);

/* Whether a licence that verified (`fresh`) is kept (design §2.1, §2.5): refused when the
 * orb has no holder (*why NO_LINK), names another holder (OTHER) or is at or below the
 * slug's watermark (WITHDRAWN); otherwise kept over an older, bad or other-holder record
 * (STORE), and the stored one stays when it is good for this holder and no older (KEEP). */
typedef enum { ORB_LIC_PUT_STORE = 0, ORB_LIC_PUT_KEEP, ORB_LIC_PUT_REFUSE } orb_lic_put_t;
orb_lic_put_t orb_lic_put_decide(const orb_licence_t *fresh, const orb_lic_state_t *st,
                                 orb_lic_rule_t *why);

/* The NVS key a slug's record of kind `prefix` ('l' licence, 'w' watermark) lives
 * under: prefix + hex(sha256(slug)[0:7]), 15 characters and a NUL. */
void orb_lic_nvs_key(char prefix, const char *slug, char out[16]);

/* The orb.lic.* words (main/net/words.en.json), from the compiled mirror. NULL for a key
 * that is not one of them. */
const char *orb_lic_word(const char *key);

/* A rule's words in one of three forms: the apps list's held cell (<= 44 bytes), the install
 * refusal and Studio report sentence (<= 120), or the glass's (after the app's title). NULL for
 * ORB_LIC_RUN. */
enum { ORB_LIC_FORM_HELD = 0, ORB_LIC_FORM_SENTENCE, ORB_LIC_FORM_GLASS };
const char *orb_lic_rule_word(orb_lic_rule_t r, int form);

#ifdef __cplusplus
}
#endif

#endif /* ORB_LICENCE_H */
