# k2-1: portable SHA-256, HMAC and X25519 for the orb, and the Python reference

## Goal

Slice K2 (orb-os-net ruling 55) needs the same four primitives on four sides. This step writes
the orb's side as one portable C file that the firmware and the host test both compile, and the
Python side as `apps/sdk/orbauth.py`, which is also the reference every other side is tested
against: it writes `tests/fixtures/k2-auth-vectors.json`, the one vector file the C (k2-2), JS
(k2-5) and Go (k2-6) tests read. Nothing calls any of it yet.

## Read first

- `docs/specs/k2-design.md` — the whole file once; §1 (primitives, the RFC vectors), §3 (commit,
  code, secret), §4 (canonical string, headers), §5 (wrap, bearer token) are what this step builds.
- `tools/host_places_test.py` — the host-test pattern: compile with host gcc `-Werror`, a
  `CK(cond, label)` harness printing `ok`/`FAIL`, rc 0 = pass, a `--mutations` mode that applies
  each listed source mutation and requires the suite to fail.
- `main/app/orb_json.h` — the style of a pure-C module header (no IDF include, block comment
  saying what it is and who tests it).
- `main/CMakeLists.txt` lines 1–80 — the `SRCS` list a new `.c` must join.
- `apps/sdk/orbsdk.py` lines 1–75 — its header and import style (stdlib only).

## Files owned

- create: `main/net/orb_crypto.h`, `main/net/orb_crypto.c` — the primitives
- create: `apps/sdk/orbauth.py` — the Python reference and client helpers
- create: `tests/fixtures/k2-auth-vectors.json` — written by `python3 apps/sdk/orbauth.py --vectors`
- create: `tools/host_crypto_test.py` — the host suite
- modify: `main/CMakeLists.txt` — add `"net/orb_crypto.c"` to `SRCS` beside the other `net/` files

## Contract

### `main/net/orb_crypto.h` (pure C99, no IDF include, `#pragma once`, `extern "C"` guards like the other headers)

```c
#define ORB_SHA256_LEN 32
typedef struct { uint32_t h[8]; uint64_t bits; uint8_t buf[64]; size_t n; } orb_sha256_ctx;
void orb_sha256_init(orb_sha256_ctx *c);
void orb_sha256_update(orb_sha256_ctx *c, const void *p, size_t n);
void orb_sha256_final(orb_sha256_ctx *c, uint8_t out[32]);          /* wipes c */
void orb_sha256(const void *p, size_t n, uint8_t out[32]);

typedef struct { orb_sha256_ctx in; uint8_t okey[64]; } orb_hmac_ctx;
void orb_hmac_init(orb_hmac_ctx *c, const uint8_t *key, size_t klen); /* key > 64 B is hashed first */
void orb_hmac_update(orb_hmac_ctx *c, const void *p, size_t n);
void orb_hmac_final(orb_hmac_ctx *c, uint8_t out[32]);              /* wipes c */
void orb_hmac_sha256(const uint8_t *key, size_t klen, const void *msg, size_t mlen, uint8_t out[32]);

void orb_x25519(uint8_t out[32], const uint8_t scalar[32], const uint8_t u[32]); /* RFC 7748 */
void orb_x25519_base(uint8_t out[32], const uint8_t scalar[32]);                 /* u = 9 */

bool orb_ct_eq(const void *a, const void *b, size_t n);   /* constant time, no early exit */
bool orb_is_zero32(const uint8_t b[32]);                  /* constant time */
void orb_wipe(void *p, size_t n);                         /* volatile writes, not optimised out */
/* Lower-case hex only. Answers bytes written, or -1 for an odd length, a non-hex or an
 * upper-case character, or more than cap bytes. */
int  orb_hex_decode(const char *hex, size_t hexlen, uint8_t *out, size_t cap);
void orb_hex_encode(const uint8_t *in, size_t n, char *out);  /* writes 2n chars and a NUL */
```

- X25519: clamp the scalar as RFC 7748 decodeScalar25519, mask the top bit of `u`, constant-time
  Montgomery ladder with a conditional swap (no branch or index on secret bits), field arithmetic
  in 16 × 16-bit limbs held in `int64_t` (the TweetNaCl layout) or any other constant-time
  representation. No heap; stack use under 1.5 KB (the httpd task may run on a 4 KB stack:
  `net_start_httpd`'s ladder). No table lookups indexed by secret data.
- Portable: compiles with `gcc -std=c99 -Wall -Wextra -Werror` on the host and with the
  ESP-IDF toolchain; no `__int128`.

### `apps/sdk/orbauth.py` (Python 3.9+, stdlib only)

Functions (names exact; bytes in, bytes or str out; hex lower case):
- `x25519(scalar: bytes, u: bytes) -> bytes`, `x25519_base(scalar) -> bytes`, `keypair() -> (sk, pk)` (os.urandom).
- `commit(pk) -> str` hex SHA-256(pk).
- `code(pk_caller, pk_orb) -> str` 6 digits (design §3 step 3).
- `pair_secret(shared, pk_caller, pk_orb) -> bytes` (design §3 step 5; raises ValueError on an all-zero shared).
- `canonical(method, target, body_sha_hex, time_s, nonce_hex, boot_hex, caller_hex) -> bytes` (design §4).
- `sign(secret, method, target, body: bytes, time_s, nonce_hex, boot_hex, caller_hex) -> dict` — the six `X-Orb-*` headers.
- `unwrap(wrapped_hex, creator_secret, key_id_hex, nonce_hex) -> bytes` (design §5; XOR is its own inverse, so `wrap = unwrap`).
- `bearer_header(key_id_hex, secret) -> str` → `"Bearer orbk_<id>_<secret hex>"`.
- `class Clock` — holds `offset` and `boot` learned from a status dict (`sync(status)`), `now()`.
- `vectors() -> dict` and a `__main__` that prints `json.dumps(vectors(), indent=1, sort_keys=True)`
  plus a newline when run as `python3 apps/sdk/orbauth.py --vectors`.

The vector file (`--vectors`, deterministic, no randomness):
```
{"sha256":[{"msg":"<hex>","out":"<hex>"}...],   # "", "abc", 55/56/63/64/65/1000 bytes of 0x61
 "hmac":[{"key":"<hex>","msg":"<hex>","out":"<hex>"}...],  # RFC 4231 case 2, a 100-byte key, an empty msg
 "x25519":[{"scalar":"<hex>","u":"<hex>","out":"<hex>"}...], # design §1's four (both publics, shared both ways)
 "pairing":{"sk_caller","pk_caller","sk_orb","pk_orb","commit","code","shared","secret"},
 "sign":{"secret","method":"POST","target":"/api/v1/config","body":"<hex of {\"tz\":\"UTC\"}>",
         "body_sha","time":1763450000,"nonce","boot","caller","canonical":"<the string>","sig"},
 "wrap":{"creator_secret","key_id","nonce","key_secret","wrapped"},
 "bearer":{"key_id","secret","header"}}
```
Deterministic inputs: `sk_caller` = SHA-256("k2 vector caller"), `sk_orb` = SHA-256("k2 vector orb"),
`secret` (sign) = the pairing's secret, `nonce` = "00112233445566778899aabbccddeeff",
`boot` = "0f1e2d3c4b5a69788796a5b4c3d2e1f0", `caller` = "a1b2c3d4e5f60718",
`key_id` = "0123456789abcdef", `key_secret` = SHA-256("k2 vector key").

### `tools/host_crypto_test.py`

- Compiles `main/net/orb_crypto.c` with a C harness (gcc `-std=c99 -O1 -Wall -Wextra -Werror`;
  also `-fsanitize=undefined` if the compiler accepts it, never ASan: see the Makefile's
  SANDBOX_SKIP note about libasan under WSL2).
- Checks: every entry of `tests/fixtures/k2-auth-vectors.json` (sha256, hmac, x25519, and the
  pairing's pk/shared/secret/commit/code and the sign's sig recomputed in C from the canonical
  string); the file equals what `orbauth.py --vectors` prints now (so a stale file fails);
  the design §1 vectors are present verbatim; 300 random cross-checks against Python's
  `hashlib`/`hmac`/`orbauth.x25519` (lengths 0–300 including 55, 56, 63, 64, 65, keys 0–150);
  streaming SHA/HMAC (split at every offset of a 130-byte message) equals one-shot; `orb_hex_decode`
  refuses odd length, `G`, upper case `A`, over-cap; `orb_ct_eq` true/false at first and last byte;
  X25519 with an all-zero `u` gives all zeros and `orb_is_zero32` says so.
- Prints one summary line `host_crypto_test: N/N passed` and exits 0 only when all pass.
- `--mutations`: at least 8 mutations of `orb_crypto.c` (a SHA round constant, the length
  padding, the HMAC ipad 0x36, the clamp `&= 248`, the ladder's swap, `121665`, the hex decoder's
  upper-case refusal, `orb_ct_eq`'s accumulate), each must make the suite fail; the run prints
  `mutations: K/K caught` and exits 0 only when every one is caught. A mutation whose text is
  not found fails the run (the suite must be rewritten, not skipped).

## Behaviour and edge cases

- `orb_sha256_update` with n = 0 and p = NULL is legal. `orb_hmac_init` with klen = 0 legal.
- `orb_hex_decode(hex, 0, …)` answers 0.
- Python `x25519` must equal the RFC vectors; `keypair()` clamps nothing itself (x25519 does).
- `orbauth.py` imports nothing outside the stdlib and runs as a module (`import orbauth`) from
  `apps/sdk/` and as a script.

## Acceptance criteria

1. `python3 tools/host_crypto_test.py` → last line `host_crypto_test: N/N passed`, rc 0.
2. `python3 tools/host_crypto_test.py --mutations` → `mutations: K/K caught` with K ≥ 8, rc 0.
3. `python3 apps/sdk/orbauth.py --vectors | cmp - tests/fixtures/k2-auth-vectors.json` → rc 0.
4. `grep -c 'net/orb_crypto.c' main/CMakeLists.txt` → 1.
5. `make check-sandbox` → green (it builds the firmware with ESP-IDF and runs every host suite,
   this one included).

## Out of scope

- No caller of these functions yet (k2-2 writes `orb_auth.c`). No mbedTLS.
- Do not modify `orb_net.c`, `settings.html`, `orbsdk.py`, anything under `tools/orb-manager/`.
- Do not touch `tools/orb-manager/internal/firmware/`, `tools/orb-manager/cmd/orbpack`,
  `tools/orb-manager/packaging`, `.github/workflows/release.yml` (another chain owns them).

## Notes

- TweetNaCl's `crypto_scalarmult` (public domain) is a fine model for the ladder; write it out
  fresh in this repo's style with a comment naming the model, not a pasted blob.
- The SHA-256 and HMAC must be the full FIPS 180-4 / RFC 2104 algorithms; streaming is required
  because the firmware hashes multi-megabyte upload bodies chunk by chunk (k2-3).
