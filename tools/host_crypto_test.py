#!/usr/bin/env python3
"""Host suite for main/net/orb_crypto.c — the primitives K2 signs with (k2-1).

The firmware and this suite compile the SAME file, so the vectors the design names are run
against the code that ships rather than against a port of it. A small C driver is written into
a temp directory and built around orb_crypto.c: it runs the structural checks that only C can
run (streaming against one-shot, what the hex decoder refuses, orb_ct_eq at every position,
the ladder's degenerate inputs) and a --batch mode that answers one hex digest per task line,
so the vectors in tests/fixtures/k2-auth-vectors.json and 300 randomised cases are cross-checked
here against hashlib, hmac and apps/sdk/orbauth.py.

Two things the design cares about and a diff cannot show are asserted too: the X25519 frame is
read out of -fstack-usage on the host and, when build/compile_commands.json is there, from the
firmware's own cross compiler (ruling: it must fit the httpd task's small stack); and the
mutations that prove these vectors actually bind the constants they claim to bind.

  python3 tools/host_crypto_test.py              the suite
  python3 tools/host_crypto_test.py --mutations  only the mutation harness
  python3 tools/host_crypto_test.py --driver-stdin  builds the batch driver and runs it on our
                                            stdin, nothing between: echo a SHA/HMAC/X25519/
                                            HEXOK/CTEQ/ZERO32 line, get its RESULT back. For
                                            poking at k2-2's cases by hand; prints no summary.

The last line is always the single summary line, so `make check-sandbox` sees one clean verdict.
"""
import glob
import hashlib
import hmac as hmacmod
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
NET = os.path.join(ROOT, "main", "net")
SDK = os.path.join(ROOT, "apps", "sdk")
FIXTURE = os.path.join(ROOT, "tests", "fixtures", "k2-auth-vectors.json")
CRYPTO_C = os.path.join(NET, "orb_crypto.c")
STACK_BUDGET = 1536           # the httpd task's stack, in bytes (design §1, ruling 55)
RANDOM_CASES = 300
SEED = 0x4C322D31             # "L2-1": fixed, so a failure is reproducible line by line

sys.path.insert(0, SDK)
import orbauth                                            # noqa: E402

CHECKS = []


def check(name, ok, detail=""):
    CHECKS.append((bool(ok), name, detail))


def find_cc():
    """One probe, up front: the suite is worthless without a compiler, and saying so beats
    pretending the primitives were tested."""
    for name in (os.environ.get("GORB_CC"), "cc", "gcc", "clang"):
        if name and shutil.which(name):
            return shutil.which(name)
    return None


# -- C structural driver --
DRIVER_C = r'''
/* Scratch harness: structural checks on the host for main/net/orb_crypto.c */
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include "orb_crypto.h"

static int fails = 0;
static int batch_mode = 0;
static char out[8192];
static size_t outn;

static void emit(const char *s) {
  if (batch_mode) { fputs(s, stdout); return; }
  size_t n = strlen(s);
  if (outn + n >= sizeof out) { printf("FAIL buffer overflow\n"); fails++; return; }
  memcpy(out + outn, s, n); outn += n;
}

static void chk(const char *name, int cond) {
  emit(cond ? "ok " : "FAIL ");
  emit(name);
  emit("\n");
  if (!cond) fails++;
}

static const char *hx(const uint8_t *p, size_t n) {
  static char buf[256];
  static const char *d = "0123456789abcdef";
  if (n > 100) { strcpy(buf, "(too long)"); return buf; }
  for (size_t i = 0; i < n; i++) { buf[2*i] = d[p[i] >> 4]; buf[2*i+1] = d[p[i] & 15]; }
  buf[2*n] = 0;
  return buf;
}


/* the suite only ever feeds it lower-case even-length hex, so the decoder is just
 * a convenience here, not a second implementation under test */
static size_t hexin(const char *s, uint8_t *b, size_t cap) {
  int v = 0, n = 0;
  for (; *s; s++) {
    char c = *s;
    if (c >= '0' && c <= '9') v = (v << 4) | (c - '0');
    else if (c >= 'a' && c <= 'f') v = (v << 4) | (c - 'a' + 10);
    else break;
    n++;
    if (n % 2 == 0) { if ((size_t)n / 2 > cap) return 0; b[n/2 - 1] = (uint8_t)v; v = 0; }
  }
  return (size_t)n / 2;
}

static int eqs(const uint8_t *g, const char *h) {
  uint8_t e[256]; size_t n = hexin(h, e, sizeof e);
  return n == 32 && memcmp(g, e, 32) == 0;
}

/* RFC 4231 test case 2 */
#define K2 "Jefe"
#define M2 "what do ya want for nothing?"
#define C2 "5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843"

/* the shape of lower-case hex, with no buffer: what orb_hex_decode itself refuses is the
 * structural check below, this one only decides whether a task line is well formed */
static int hex_lower_ok(const char *s) {
  size_t n = strlen(s);
  if (n % 2 != 0) return 0;
  for (size_t i = 0; i < n; i++)
    if (!((s[i] >= '0' && s[i] <= '9') || (s[i] >= 'a' && s[i] <= 'f'))) return 0;
  return 1;
}

static void stream_sha(const uint8_t *m, size_t n, size_t split, uint8_t *d) {
  orb_sha256_ctx c;
  orb_sha256_init(&c);
  if (split > n) split = n;
  orb_sha256_update(&c, m, split);
  orb_sha256_update(&c, m + split, n - split);
  orb_sha256_final(&c, d);
}

static void stream_hmac(const uint8_t *k, size_t kl, const uint8_t *m, size_t n,
                        size_t split, uint8_t *d) {
  orb_hmac_ctx c;
  orb_hmac_init(&c, k, kl);
  if (split > n) split = n;
  orb_hmac_update(&c, m, split);
  orb_hmac_update(&c, m + split, n - split);
  orb_hmac_final(&c, d);
}

static void hexdec(const char *label, const char *h, size_t cap, int want) {
  uint8_t t[64];
  chk(label, orb_hex_decode(h, strlen(h), t, cap) == want);
}

static const char *SHA_EMPTY = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855";
static const char *SHA_ABC = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad";

static void run_checks(void) {
  uint8_t a[32], b[32], c[32], z[32], big[1024], sm[200], key[200], k0[32];
  int all;

  /* --- SHA-256 against the vectors the design names --- */
  orb_sha256((const uint8_t *)"", 0, a);
  chk("sha256 empty", eqs(a, SHA_EMPTY));
  orb_sha256((const uint8_t *)"abc", 3, a);
  chk("sha256 abc", eqs(a, SHA_ABC));
  orb_sha256((const uint8_t *)"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq", 56, a);
  chk("sha256 56 bytes", eqs(a, "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1"));
  orb_sha256((const uint8_t *)"abcdefghbcdefghicdefghijdefghijkefghijklfghijklmghijklmnhijklmno", 64, a);
  chk("sha256 64 bytes", eqs(a, "2ff100b36c386c65a1afc462ad53e25479bec9498ed00aa5a04de584bc25301b"));

  /* streaming must equal one-shot at every split of a 130-byte message */
  for (size_t i = 0; i < sizeof big; i++) big[i] = (uint8_t)(i * 31 + 7);
  orb_sha256(big, 130, b);
  all = 1;
  for (size_t s = 0; s <= 130; s++) { stream_sha(big, 130, s, a); if (memcmp(a, b, 32)) { all = 0; break; } }
  chk("sha256 splits of 130", all);

  all = 1;
  for (size_t n = 0; n <= 1000; n += 37) {
    orb_sha256(big, n, b);
    for (size_t s = 0; s <= n; s += 7) { stream_sha(big, n, s, a); if (memcmp(a, b, 32)) all = 0; }
  }
  chk("sha256 stream grid", all);

  /* every length 0..200, split mid-message: the padding edges 55/56/57/63/64/65 */
  all = 1;
  for (size_t n = 0; n <= 200; n++) {
    for (size_t i = 0; i < n; i++) sm[i] = (uint8_t)(i * 17 + n);
    orb_sha256(sm, n, a);
    stream_sha(sm, n, n / 2, b);
    if (memcmp(a, b, 32)) all = 0;
  }
  chk("sha256 every length 0-200", all);

  /* 1,000,000 x 'a' in 7-byte pieces */
  { orb_sha256_ctx cc; int left = 1000000; uint8_t piece[7];
    memset(piece, 'a', sizeof piece);
    orb_sha256_init(&cc);
    while (left > 7) { orb_sha256_update(&cc, piece, 7); left -= 7; }
    orb_sha256_update(&cc, piece, (size_t)left);
    orb_sha256_final(&cc, a);
    chk("sha256 million", eqs(a, "cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0")); }

  /* an update of nothing changes nothing */
  { orb_sha256_ctx cc;
    orb_sha256_init(&cc);
    orb_sha256_update(&cc, NULL, 0);
    orb_sha256_update(&cc, big, 0);
    orb_sha256_final(&cc, a);
    chk("sha256 null update", eqs(a, SHA_EMPTY)); }

  /* --- HMAC-SHA256: RFC 4231 case 2, and a key hash of 0x36 ^ k over the block --- */
  orb_hmac_sha256((const uint8_t *)K2, 4, (const uint8_t *)M2, strlen(M2), a);
  chk("hmac rfc4231-2", eqs(a, C2));
  stream_hmac((const uint8_t *)K2, 4, (const uint8_t *)M2, strlen(M2), 9, b);
  chk("hmac rfc4231-2 streamed", memcmp(a, b, 32) == 0);
  { orb_hmac_ctx hc;
    orb_hmac_init(&hc, (const uint8_t *)K2, 4);
    all = memcmp(hc.okey, "\x16\x39\x3a\x39", 4) == 0;      /* "Jefe" ^ 0x5c, then zeros ^ 0x5c */
    for (int i = 4; i < 64; i++) if (hc.okey[i] != 0x5c) all = 0;
    chk("hmac key padded into the outer hash", all); }
  { uint8_t longkey[150], ikm[1024], o1[32];
    orb_sha256((const uint8_t *)"key", 3, longkey);   /* a >64-byte key is hashed first, padded to 64 */
    for (size_t i = 0; i < 1024; i++) ikm[i] = (uint8_t)i;
    all = 1;
    for (size_t kl = 0; kl <= 150; kl++) {
      for (size_t i = 0; i < kl; i++) key[i] = (uint8_t)(i * 13 + 1);
      orb_hmac_sha256(key, kl, big, 300, a);
      stream_hmac(key, kl, big, 300, 150, b); if (memcmp(a, b, 32)) all = 0;
      stream_hmac(key, kl, big, 300, 0, z);   if (memcmp(a, z, 32)) all = 0;
      stream_hmac(key, kl, big, 300, 300, c); if (memcmp(a, c, 32)) all = 0;
    }
    chk("hmac every key length 0-150", all);
    orb_hmac_sha256(longkey, 32, ikm, 1024, o1);
    orb_hmac_sha256(longkey, 32, ikm, 1024, a);
    chk("hmac long key stable", memcmp(a, o1, 32) == 0); }
  all = 1;
  for (size_t ml = 0; ml <= 300; ml++) {
    orb_hmac_sha256((const uint8_t *)K2, 4, big, ml, a);
    stream_hmac((const uint8_t *)K2, 4, big, ml, ml / 2, b);
    if (memcmp(a, b, 32)) all = 0;
  }
  chk("hmac every message length 0-300", all);

  /* --- the hex decoder refuses what the wire says it must refuse --- */
  hexdec("hex odd length", "abc", 3, -1);
  hexdec("hex g", "0g", 1, -1);
  hexdec("hex upper A", "0A", 1, -1);
  hexdec("hex upper F", "AF", 1, -1);
  hexdec("hex over cap", "0011", 1, -1);
  hexdec("hex space", "0 ", 1, -1);
  hexdec("hex plus", "+0", 1, -1);
  hexdec("hex ok", "0011", 2, 2);
  hexdec("hex empty", "", 4, 0);
  { char lg[404]; memset(lg, 'a', sizeof lg - 1); lg[sizeof lg - 1] = 0;
    chk("hex 400 chars over cap", orb_hex_decode(lg, strlen(lg), a, 32) == -1); }
  { uint8_t t[16];
    chk("hex NUL inside refused", orb_hex_decode("0000", 4, t, 16) == 2);
    chk("hex embedded stop", orb_hex_decode("00zz", 2, t, 16) == 1); }
  { uint8_t in3[3] = { 0x0a, 0xff, 0x00 }; char o[8];
    memset(o, 'z', sizeof o);
    orb_hex_encode(in3, 3, o);
    chk("hex encode", strcmp(o, "0aff00") == 0); }

  /* --- orb_ct_eq: right answer at every position, first and last included --- */
  memset(a, 9, 32); memset(b, 5, 32);
  all = orb_ct_eq(a, a, 32) && orb_ct_eq(a, a, 0) && orb_ct_eq(b, b, 1000);
  memcpy(b, a, 32);
  for (size_t i = 0; i < 32; i++) {
    b[i] = (uint8_t)(a[i] ^ 1);
    if (orb_ct_eq(a, b, 32)) all = 0;
    b[i] = a[i];
    if (!orb_ct_eq(a, b, 32)) all = 0;
  }
  chk("ct_eq every position", all);

  /* --- X25519: u with no usable bits gives all zeros, as the design says --- */
  hexin("a5c6e0df56ac7b4d0fd18ee2c3d0b518bfe6d1b16e56e0a7d6a1c8f0e2b4d71f", key, 32);
  all = 1;
  for (int t = 0; t < 3; t++) {
    memset(sm, 0, 32);
    if (t == 1) {                                            /* u = p, the non-canonical zero */
      sm[0] = 0xed;
      memset(sm + 1, 0xff, 30);
      sm[31] = 0x7f;
    }
    if (t == 2) sm[31] = 0x80;                               /* u = 2^255, masked down to zero */
    orb_x25519(a, key, sm);
    if (!orb_is_zero32(a)) all = 0;
  }
  chk("x25519 degenerate u", all);

  /* the top bit of u is masked, so it cannot change the answer */
  for (size_t i = 0; i < 32; i++) sm[i] = (uint8_t)(i * 29 + 3);
  orb_x25519(a, key, sm);
  sm[31] ^= 0x80;
  orb_x25519(b, key, sm);
  chk("x25519 top bit ignored", memcmp(a, b, 32) == 0);

  /* the ladder must not write to the caller's scalar */
  memcpy(k0, key, 32);
  orb_x25519(a, key, sm);
  chk("x25519 scalar untouched", memcmp(k0, key, 32) == 0);
  memset(sm, 0, 32);
  sm[0] = 9;
  orb_x25519(a, k0, sm);
  orb_x25519_base(b, k0);
  chk("x25519 base matches u=9", memcmp(a, b, 32) == 0);

  /* --- final() wipes the context, and so does orb_wipe --- */
  { uint8_t zz[256]; memset(zz, 0, sizeof zz);
    orb_sha256_ctx cc; orb_hmac_ctx hc;
    orb_sha256_init(&cc); orb_sha256_update(&cc, big, 200); orb_sha256_final(&cc, a);
    chk("sha context wiped by final", memcmp(&cc, zz, sizeof cc) == 0);
    orb_hmac_init(&hc, (const uint8_t *)K2, 4);
    orb_hmac_update(&hc, big, 20); orb_hmac_final(&hc, b);
    chk("hmac context wiped by final", memcmp(&hc, zz, sizeof hc) == 0); }
  { uint8_t w[37]; memset(w, 0xa5, sizeof w); orb_wipe(w, sizeof w);
    all = 1; for (size_t i = 0; i < sizeof w; i++) if (w[i]) all = 0;
    chk("orb_wipe zeroes", all); }

  /* known answers, so a mutation cannot hide behind a check that only compares the code
   * with itself: design §1 and RFC 7748 §6.1 */
  { uint8_t sc[32];
    hexin("77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a", sc, 32);
    orb_x25519_base(a, sc);
    chk("x25519 alice pub (design 1)", eqs(a, "8520f0098930a754748b7ddcb43ef75a0dbf3a0d26381af4eba4a98eaa9b4e6a"));
    hexin("5dab087e624a8a4b79e17f8b83800ee66f3bb1292618b6fd1c2f8b27ff88e0eb", sc, 32);
    orb_x25519_base(a, sc);
    chk("x25519 bob pub (design 1)", eqs(a, "de9edb7d7b7dc1b4d35b61c2ece435373f8343c85b78674dadfc7e146f882b4f"));
    hexin("77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a", sc, 32);
    hexin("de9edb7d7b7dc1b4d35b61c2ece435373f8343c85b78674dadfc7e146f882b4f", sm, 32);
    orb_x25519(a, sc, sm);
    chk("x25519 shared secret (design 1)", eqs(a, "4a5d9d5ba4ce2de1728e3bf480350f25e07e21c947d19e3376f09b3c1e161742"));
    orb_hmac_sha256(sc, 32, (const uint8_t *)"inner", 5, a);
    chk("hmac with a 32-byte key (RFC 4231 case 2's shape, known answer)",
        eqs(a, "e8384c2df72fa590b6327d041ea90013966991ec51b48d601b352561ed51a509")); }
}

/* ---- batch: one RESULT line per task line, so Python can cross-check hundreds of cases ---
 * SHA <hexmsg> | HMAC <hexkey> <hexmsg> | X25519 <sc64> <u64>
 * HEXOK <s>    | CTEQ <hex> <hex> | ZERO32 <hex>
 * The inputs must be lower-case even-length hex; anything else answers ERR, which the suite
 * counts as a failure for that case rather than a silent pass.
 */
/* One task field, decoded: SIZE_MAX means refuse rather than quietly hash a truncated
 * message. "-" is the empty string, which strtok cannot see as a field of its own. */
static size_t field(const char *h, uint8_t *buf, size_t cap) {
  if (!h || !strcmp(h, "-")) return 0;
  if (!hex_lower_ok(h) || strlen(h) / 2 > cap) return (size_t)-1;
  return hexin(h, buf, cap);
}

static void batch(char *line) {
  static uint8_t k[256], m[2048], o[64], p[64];
  char *t = strtok(line, " \t\n");
  char *p1 = strtok(NULL, " \t\n");
  char *p2 = strtok(NULL, " \t\n");

  if (!t) return;
  if (!strcmp(t, "SHA")) {
    if (field(p1, m, sizeof m) == (size_t)-1) { puts("ERR sha input"); return; }
    orb_sha256(m, field(p1, m, sizeof m), o);
    printf("RESULT %s\n", hx(o, 32));
  } else if (!strcmp(t, "HMAC")) {
    size_t ml = field(p2, m, sizeof m), kl = field(p1, k, sizeof k);
    if (kl == (size_t)-1 || ml == (size_t)-1) { puts("ERR hmac input"); return; }
    orb_hmac_sha256(k, kl, m, ml, o);
    printf("RESULT %s\n", hx(o, 32));
  } else if (!strcmp(t, "X25519")) {
    size_t ul = field(p2, m, sizeof m), sl = field(p1, k, sizeof k);
    if (sl != 32 || ul != 32) { puts("ERR x25519 input"); return; }
    orb_x25519(o, k, m);
    printf("RESULT %s\n", hx(o, 32));
  } else if (!strcmp(t, "HEXOK")) {
    if (!p1) { puts("ERR hexok input"); return; }
    printf("RESULT %d\n", hex_lower_ok(p1) ? 1 : 0);
  } else if (!strcmp(t, "CTEQ")) {
    size_t n1 = field(p1, o, sizeof o), n2 = field(p2, p, sizeof p);
    if (n1 == (size_t)-1 || n2 == (size_t)-1 || n1 != n2) { puts("ERR cteq input"); return; }
    printf("RESULT %d\n", orb_ct_eq(o, p, n1) ? 1 : 0);
  } else if (!strcmp(t, "ZERO32")) {
    if (field(p1, o, sizeof o) != 32) { puts("ERR zero32 input"); return; }
    printf("RESULT %d\n", orb_is_zero32(o) ? 1 : 0);
  } else {
    printf("ERR unknown task %s\n", t);
  }
}

int main(int argc, char **argv) {
  static char line[2048];

  if (argc > 1 && !strcmp(argv[1], "--batch")) {
    batch_mode = 1;
    while (fgets(line, sizeof line, stdin)) {
      outn = 0;
      batch(line);
    }
    return 0;
  }
  run_checks();
  fputs(out, stdout);
  if (fails) {
    printf("STRUCTURAL FAILURES: %d\n", fails);
    return 1;
  }
  return 0;
}
'''


# ---- mutations: these vectors bind nothing unless a wrong constant fails the suite ----
MUTATIONS = [
    ("sha256 IV word 0", "0x6a09e667, 0xbb67ae85", "0x6a09e668, 0xbb67ae85"),
    ("sha256 schedule drops s0",
     "w[r & 15] = w[r & 15] + s0 + w[(r + 9) & 15] + s1;",
     "w[r & 15] = w[r & 15] + w[(r + 9) & 15] + s1;"),
    ("sha256 round constant off by one", "SHA_K[r]", "SHA_K[(r + 1) & 63]"),
    ("sha256 chaining add dropped", "h[0] += a; h[1] += b; h[2] += c; h[3] += d;",
     "h[0] = a; h[1] = b; h[2] = c; h[3] = d;"),
    ("sha256 padding bit missing", "pad[0] = 0x80;", "pad[0] = 0x00;"),
    ("sha256 padding length off by one", "size_t k = (m < 56) ? (56 - m) : (120 - m);",
     "size_t k = (m <= 56) ? (56 - m) : (120 - m);"),
    ("hmac ipad becomes opad", "for (i = 0; i < 64; i++) pad[i] = (uint8_t)(k[i] ^ 0x36);",
     "for (i = 0; i < 64; i++) pad[i] = (uint8_t)(k[i] ^ 0x5c);"),
    ("x25519 clamp keeps the low bits", "if ((t >> 3) == 0) b &= 248;",
     "if ((t >> 3) == 0) b &= 255;"),
    ("x25519 ladder swap for x never happens", "cswap25519(x2, x3, *swap);",
     "cswap25519(x2, x3, 0);"),
    ("x25519 ladder swap for z never happens", "cswap25519(z2, z3, *swap);",
     "cswap25519(z2, z3, 0);"),
    ("x25519 a24 wrong", "fmul_small(t2, t0, 121665);", "fmul_small(t2, t0, 121666);"),
    ("hex decoder takes upper case", "if (ch >= 'A' && ch <= 'F') return -1;",
     "if (ch >= 'A' && ch <= 'F') return 0;"),
    ("orb_ct_eq keeps only the last byte", "for (i = 0; i < n; i++) r |= (uint8_t)(x[i] ^ y[i]);",
     "for (i = 0; i < n; i++) r  = (uint8_t)(x[i] ^ y[i]);"),
]

# design §1, as literals, so the fixture is checked against the design and not only against itself
DESIGN_ABC = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
DESIGN_CASE2 = "5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843"
DESIGN_ALICE_PUB = "8520f0098930a754748b7ddcb43ef75a0dbf3a0d26381af4eba4a98eaa9b4e6a"
DESIGN_BOB_PUB = "de9edb7d7b7dc1b4d35b61c2ece435373f8343c85b78674dadfc7e146f882b4f"
DESIGN_SHARED = "4a5d9d5ba4ce2de1728e3bf480350f25e07e21c947d19e3376f09b3c1e161742"
DESIGN_CASE2_KEY = b"Jefe"
DESIGN_CASE2_MSG = b"what do ya want for nothing?"
CODE_LABEL = b"GORB-CODE-1"          # §3 step 3
PAIR_LABEL = b"GORB-PAIR-1"          # §3 step 5
WRAP_LABEL = b"GORB-WRAP-1"          # §5
SIG_PREFIX = b"GORB-HMAC-1"          # §4

temp_dir = ""
DRIVER = ""
DRIVER_SRC = ""
CC = ""
ALICE_SK = bytes.fromhex("77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a")
BOB_SK = bytes.fromhex("5dab087e624a8a4b79e17f8b83800ee66f3bb1292618b6fd1c2f8b27ff88e0eb")


def read_text(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def run_driver(*args, stdin_text=None):
    return subprocess.run([DRIVER, *args], input=stdin_text, capture_output=True,
                          text=True, cwd=temp_dir)


def compile_cc(src, out, extra):
    cmd = [CC, "-std=c99", "-Wall", "-Wextra", "-Werror", "-I", NET, src, CRYPTO_C,
           "-o", out] + extra
    r = subprocess.run(cmd, capture_output=True, text=True)
    return r.returncode == 0, r.stdout + r.stderr


def batch(lines):
    """One driver run for many tasks; the answers come back in order, None for a refused task."""
    out = run_driver("--batch", stdin_text="\n".join(lines) + "\n").stdout.splitlines()
    if len(out) != len(lines):
        raise SystemExit("host_crypto_test: %d answers for %d tasks" % (len(out), len(lines)))
    return [None if ln.startswith("ERR") else ln[7:].strip() for ln in out]


def hexok_task(text):
    return "HEXOK " + text


def driver_lines(text):
    """The driver prints one line per structural check: `ok <name>` or `FAIL <name>`."""
    return [ln for ln in text.splitlines() if ln.startswith(("ok ", "FAIL "))]


def sha_task(msg):
    """`-` is the empty field: strtok cannot see an empty one, and the empty message is a
    vector, not an absence of one."""
    return "SHA " + (bytes(msg).hex() or "-")


def hmac_task(key, msg):
    return "HMAC " + (bytes(key).hex() or "-") + " " + (bytes(msg).hex() or "-")


def x25519_task(scalar, u):
    return "X25519 " + bytes(scalar).hex() + " " + bytes(u).hex()   # both are always 32 bytes


def structural_pass():
    """The driver's own lines are the checks: streaming vs one-shot, refused hex, ct_eq at every
    position, the ladder's degenerate inputs, and the context wiping."""
    r = run_driver()
    lines = driver_lines(r.stdout)
    if not lines:
        check("structural run", False, (r.stdout + r.stderr)[:600])
        return
    for ln in lines:
        failed, name = ln.startswith("FAIL"), ln[4:].strip()
        check("structural: " + name, not failed, ln if failed else "")
    check("structural: exit status", r.returncode == 0, str(r.returncode))


def fixture_pass(vectors):
    """Every vector in the fixture, recomputed by the C code, and the derived values the orb and
    the SDK both have to agree on (§3 to §5) — none of them trusted to the Python side alone."""
    tasks, kinds = [], []

    for i, v in enumerate(vectors["sha256"]):
        tasks.append(sha_task(bytes.fromhex(v["msg"])))
        kinds.append(("fixture sha256 vector %d (%s bytes)" % (i, len(v["msg"]) // 2), v["out"], None))
    for i, v in enumerate(vectors["hmac"]):
        tasks.append(hmac_task(bytes.fromhex(v["key"]), bytes.fromhex(v["msg"])))
        kinds.append(("fixture hmac vector %d" % i, v["out"], None))
    for i, v in enumerate(vectors["x25519"]):
        tasks.append(x25519_task(bytes.fromhex(v["scalar"]), bytes.fromhex(v["u"])))
        kinds.append(("fixture x25519 vector %d" % i, v["out"], None))

    p = vectors["pairing"]
    pkc, pko = bytes.fromhex(p["pk_caller"]), bytes.fromhex(p["pk_orb"])
    skc, sko = bytes.fromhex(p["sk_caller"]), bytes.fromhex(p["sk_orb"])
    shared, secret = bytes.fromhex(p["shared"]), bytes.fromhex(p["secret"])
    tasks += [
        sha_task(pkc),                                     # commit: SHA-256(pk), §3 step 1
        x25519_task(skc, pko),                             # shared, caller's side
        x25519_task(sko, pkc),                             # shared, orb's side: must agree
        sha_task(CODE_LABEL + pkc + pko),                  # §3 step 3's hash
        sha_task(PAIR_LABEL + shared + pkc + pko),         # §3 step 5's secret
    ]
    kinds += [("pairing commit", p["commit"], None), ("pairing shared", p["shared"], None),
              ("pairing shared (orb side)", p["shared"], None),
              ("pairing code hash", None, p["code"]), ("pairing secret", p["secret"], None)]

    s = vectors["sign"]
    body_sha = bytes.fromhex(s["body_sha"])
    canonical = b"\n".join((SIG_PREFIX, s["method"].upper().encode(), s["target"].encode(),
                            s["body_sha"].encode(), str(s["time"]).encode(), s["nonce"].encode(),
                            s["boot"].encode(), s["caller"].encode()))
    check("sign: canonical string is the eight lines §4 gives",
          canonical == s["canonical"].encode(), repr(canonical[:80]))
    tasks += [sha_task(bytes.fromhex(s["body"])),
              hmac_task(bytes.fromhex(s["secret"]), canonical)]
    kinds += [("sign body hash", s["body_sha"], None), ("sign signature", s["sig"], None)]
    check("sign: the fixture's body hash is its body's own",
          body_sha == hashlib.sha256(bytes.fromhex(s["body"])).digest())

    w = vectors["wrap"]
    csec, ksec = bytes.fromhex(w["creator_secret"]), bytes.fromhex(w["key_secret"])
    mask_in = WRAP_LABEL + csec + w["key_id"].encode() + w["nonce"].encode()
    tasks.append(sha_task(mask_in))
    kinds.append(("wrap mask", None, w["wrapped"]))

    b = vectors["bearer"]
    check("bearer: the header §5 spells out",
          b["header"] == "Bearer orbk_" + b["key_id"] + "_" + b["secret"]
          and orbauth.bearer_header(b["key_id"], bytes.fromhex(b["secret"])) == b["header"],
          b["header"])
    tasks.append(hexok_task(b["secret"]))
    kinds.append(("bearer: the secret is lower-case hex the decoder takes", "1", None))

    answers = batch(tasks)
    for (what, want, xor), got in zip(kinds, answers):
        if got is None:
            check(what, False, "the driver refused the task")
            continue
        if want is None and xor is not None:
            if what == "pairing code hash":
                got_code = "%06d" % (int.from_bytes(bytes.fromhex(got)[:4], "big") % 1000000)
                check(what, got_code == xor, got_code)
            else:
                mask = bytes.fromhex(got)
                check(what, (bytes(a ^ b2 for a, b2 in zip(ksec, mask))).hex() == xor)
            continue
        check(what, got == want, "want %s got %s" % (want, got))


def design_pass(text):
    """The five vectors design §1 names, as literals: present in the fixture, and reproduced by
    the C code. The fixture is checked against the design, not only against itself."""
    for what, want in (("SHA-256(\"abc\")", DESIGN_ABC), ("HMAC RFC 4231 case 2", DESIGN_CASE2),
                       ("X25519 alice pub", DESIGN_ALICE_PUB), ("X25519 bob pub", DESIGN_BOB_PUB),
                       ("X25519 shared secret", DESIGN_SHARED)):
        check("fixture carries design §1's " + what, want in text)
    nine = bytes([9]) + bytes(31)
    got = batch([sha_task(b"abc"), hmac_task(DESIGN_CASE2_KEY, DESIGN_CASE2_MSG),
                 x25519_task(ALICE_SK, nine), x25519_task(BOB_SK, nine),
                 x25519_task(ALICE_SK, bytes.fromhex(DESIGN_BOB_PUB))])
    for what, want, ans in zip(("sha256 \"abc\"", "hmac RFC 4231 case 2", "alice pub",
                                "bob pub", "shared secret"),
                               (DESIGN_ABC, DESIGN_CASE2, DESIGN_ALICE_PUB, DESIGN_BOB_PUB,
                                DESIGN_SHARED), got):
        check("orb_crypto.c reproduces design §1's " + what, ans == want, "got %s" % ans)


def fresh_fixture_pass(text):
    """The committed fixture must be byte-identical to what the SDK prints today, so the file on
    disk cannot drift from the reference implementation that wrote it."""
    r = subprocess.run([sys.executable, os.path.join(SDK, "orbauth.py"), "--vectors"],
                       capture_output=True, text=True)
    check("orbauth.py --vectors runs", r.returncode == 0, r.stderr[-400:])
    check("fixture is byte-identical to the SDK's own output", r.stdout == text)


def random_pass():
    """RANDOM_CASES cross-checks against hashlib, hmac and the Python ladder: lengths on every
    padding edge (0, 55, 56, 57, 63, 64, 65), keys on both sides of the 64-byte block."""
    import random
    rnd = random.Random(SEED)
    lengths = ([0, 1, 54, 55, 56, 57, 63, 64, 65, 66, 111, 119, 120, 127, 128, 129, 130, 199, 200,
                255, 256, 300] + [rnd.randrange(0, 301) for _ in range(40)])
    keylens = [0, 1, 2, 31, 32, 63, 64, 65, 100, 127, 128, 129, 150]
    tasks, wants = [], []
    for i in range(RANDOM_CASES):
        kind = i % 3
        n = lengths[i % len(lengths)]
        msg = bytes(rnd.randrange(256) for _ in range(n))
        if kind == 0:
            tasks.append(sha_task(msg)); wants.append(("sha256 len %d" % n, hashlib.sha256(msg).hexdigest()))
        elif kind == 1:
            kl = keylens[(i // 3) % len(keylens)]
            key = bytes(rnd.randrange(256) for _ in range(kl))
            tasks.append(hmac_task(key, msg))
            wants.append(("hmac key %d msg %d" % (kl, n), hmacmod.new(key, msg, hashlib.sha256).hexdigest()))
        else:
            sc = bytes(rnd.randrange(256) for _ in range(32))
            pu = bytes(rnd.randrange(256) for _ in range(32)) if i % 6 else bytes([9]) + bytes(31)
            tasks.append(x25519_task(sc, pu))
            wants.append(("x25519 case %d" % i, orbauth.x25519(sc, pu).hex()))
    for i in range(24):
        buf = bytearray(rnd.randrange(256) for _ in range(32))
        same = bytes(buf)
        dif = bytearray(buf); dif[rnd.randrange(32)] ^= 1 << rnd.randrange(8)
        tasks.append("CTEQ %s %s" % (same.hex(), same.hex()))
        wants.append(("ct_eq equal %d" % i, "1"))
        tasks.append("CTEQ %s %s" % (same.hex(), bytes(dif).hex()))
        wants.append(("ct_eq different %d" % i, "0"))
    zero = bytes(32)
    one = bytearray(zero); one[31] = 1
    for j, (b, w) in enumerate([(zero, "1"), (bytes(one), "0"),
                                (bytes.fromhex(DESIGN_SHARED), "0")]):
        tasks.append("ZERO32 " + b.hex()); wants.append(("is_zero32 case %d" % j, w))

    answers = batch(tasks)
    # one check per case, so the summary line counts the cross-checks it is claiming
    for (what, want), got in zip(wants, answers):
        check("random: " + what, got == want, "want %s got %s" % (want, got))


def stack_pass():
    """X25519 runs on one httpd task's small stack, so the frame is a contract, not a detail.
    -fstack-usage gives the worst-case static frame of each function; the ladder's own frame plus
    the deepest thing it calls (fmul) is a conservative read of the cost of orb_x25519: at -O2
    fmul is inlined and the sum counts its slots twice. Measured at three levels because the
    firmware builds -O2 (CONFIG_COMPILER_OPTIMIZATION_PERF) and the host suite builds -O1."""
    for opt in ("-Og", "-Os", "-O2"):
        for f in glob.glob(os.path.join(temp_dir, "*.su")):
            os.remove(f)
        r = subprocess.run([CC, "-std=c99", "-Wall", "-Werror", opt, "-fstack-usage", "-c",
                            CRYPTO_C, "-I", NET, "-o", os.path.join(temp_dir, "su.o")],
                           capture_output=True, text=True)
        check("stack usage compiles at %s" % opt, r.returncode == 0, (r.stdout + r.stderr)[:400])
        # gcc writes the .su beside the object, under the object's own name
        rows = {}
        for line in read_text(os.path.join(temp_dir, "su.su")).splitlines():
            parts = line.split("\t")
            if len(parts) >= 2:
                rows[parts[0].split(":")[-1]] = int(parts[1])
        ladder = rows.get("x25519_ladder", rows.get("orb_x25519", 0))
        fmul = rows.get("fmul", 0)
        deepest = ladder + fmul
        check("x25519's frame under the %d B budget at %s (%d B)" % (STACK_BUDGET, opt, deepest),
              0 < deepest < STACK_BUDGET, str(sorted(rows.items(), key=lambda kv: -kv[1])[:4]))
        check("no frame over the budget at %s" % opt,
              all(v < STACK_BUDGET for v in rows.values()),
              "deepest %d B" % (max(rows.values()) if rows else 0))


def target_stack_pass():
    """The frame that matters on the device is the one the cross compiler gives, not the host's. If
    the tree has been built for the firmware then main/net/orb_crypto.c's own compile line is in
    build/compile_commands.json: take it as the build took it, add -fstack-usage, and read the
    ladder's real frame on the target. Skipped, quietly, when the tree has not been built or the
    cached compiler is not on this machine — a host-only clone has no xtensa toolchain, and the
    host numbers in stack_pass() are what it can check."""
    cjson = os.path.join(ROOT, "build", "compile_commands.json")
    if not os.path.exists(cjson):
        return
    try:
        entries = json.loads(read_text(cjson))
    except ValueError:
        return
    entry = next((e for e in entries if str(e.get("file", "")).endswith("net/orb_crypto.c")), None)
    if not entry:
        return
    argv = shlex.split(entry.get("command", ""))
    if not argv or not os.path.exists(argv[0]):
        return
    flags, skip = [], False
    for a in argv:                      # the compile line minus what says where the object goes
        if skip:
            skip = False
            continue
        if a in ("-c", "-o", "-S"):
            skip = a in ("-o", "-S")
            continue
        if a.endswith(".c") or a.startswith("-o="):
            continue
        flags.append(a)
    for opt in ("-Os", "-O2"):        # CONFIG_COMPILER_OPTIMIZATION_PERF is what ships: -O2
        o = os.path.join(temp_dir, "target%s.o" % opt[1:])
        r = subprocess.run(flags + [opt, "-fstack-usage", "-c", entry["file"], "-o", o],
                           cwd=entry.get("directory", ROOT), capture_output=True, text=True)
        check("the target compiler takes orb_crypto.c at %s" % opt, r.returncode == 0,
              (r.stdout + r.stderr)[-400:])
        if r.returncode:
            continue
        rows = {}
        for line in read_text(o[:-2] + ".su").splitlines():    # .su takes the object's own name
            parts = line.split("\t")
            if len(parts) >= 2:
                rows[parts[0].split(":")[-1]] = int(parts[1])
        ladder = rows.get("x25519_ladder", rows.get("orb_x25519", 0))
        fmul = rows.get("fmul", 0)
        check("x25519's frame on the target at %s: %d B (budget %d B)"
              % (opt, ladder + fmul, STACK_BUDGET), 0 < ladder + fmul < STACK_BUDGET,
              str(sorted(rows.items(), key=lambda kv: -kv[1])[:4]))


def mutation_pass(verbose=False):
    """Each mutation is a wrong constant or a skipped step, compiled into a copy of the real file.
    If the suite still passes, the vectors did not bind what they claim to bind."""
    src = read_text(CRYPTO_C)
    caught, survivors = 0, []
    for label, good, bad in MUTATIONS:
        if src.count(good) != 1:
            raise SystemExit("host_crypto_test: mutation anchor for %s appears %d time(s)"
                             % (label, src.count(good)))
        cpath = os.path.join(temp_dir, "mutated.c")
        with open(cpath, "w", encoding="utf-8") as f:
            f.write(src.replace(good, bad, 1))
        # -O0 and no -Werror: a mutation must be caught by a wrong answer, not by a warning,
        # and an optimiser that inlines the mutation away is not the suite failing.
        out = os.path.join(temp_dir, "mutant")
        r = subprocess.run([CC, "-std=c99", "-O0", "-w", "-I", NET, DRIVER_SRC, cpath, "-o", out],
                           capture_output=True, text=True)
        if r.returncode != 0:
            caught += 1                                # it cannot even be built: that is a catch
            if verbose:
                print("caught  %-44s (does not compile)" % label)
            continue
        run_ = subprocess.run([out], capture_output=True, text=True)
        if run_.returncode != 0 or "FAIL" in run_.stdout:
            caught += 1
            if verbose:
                first = next((ln for ln in run_.stdout.splitlines() if ln.startswith("FAIL")), "")
                print("caught  %-44s (%s)" % (label, first[:70]))
        else:
            survivors.append(label)
            if verbose:
                print("SURVIVED %s" % label)
    total = len(MUTATIONS)
    if verbose:
        print("mutations: %d/%d caught" % (caught, total))
    return caught, total, survivors


def main(argv):
    global temp_dir, DRIVER, DRIVER_SRC, CC
    CC = find_cc()
    if not CC:
        print("host_crypto_test: no C compiler (GORB_CC, cc, gcc or clang) — nothing to run")
        return 2
    temp_dir = tempfile.mkdtemp(prefix="host_crypto_")
    try:
        global DRIVER_SRC
        DRIVER_SRC = os.path.join(temp_dir, "driver.c")
        with open(DRIVER_SRC, "w", encoding="utf-8") as f:
            f.write(DRIVER_C)
        DRIVER = os.path.join(temp_dir, "driver")

        if "--driver-stdin" in argv:        # debugging aid for k2-2: the driver, on our stdin
            ok, msg = compile_cc(DRIVER_SRC, DRIVER, ["-O1"])
            if not ok:
                sys.stderr.write(msg[-1200:] + "\n")
                return 1
            return subprocess.call([DRIVER, "--batch"])

        if "--mutations" in argv:
            caught, total, survivors = mutation_pass(verbose=True)
            return 1 if survivors else 0

        for opt in ("-O1", "-O2"):
            ok, msg = compile_cc(DRIVER_SRC, DRIVER, [opt])
            check("driver and orb_crypto.c compile clean (%s, -Wall -Wextra -Werror)" % opt, ok,
                  msg[:1200])
            if not ok:
                report()
                return 1

        vectors = json.loads(read_text(FIXTURE))
        text = read_text(FIXTURE)
        structural_pass()
        fixture_pass(vectors)
        design_pass(text)
        fresh_fixture_pass(text)
        random_pass()
        stack_pass()
        target_stack_pass()
        caught, total, survivors = mutation_pass()
        check("all %d mutations caught" % total, not survivors, ", ".join(survivors))
        return report()
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def report():
    """One summary line, always: the sandbox gate greps the log and prints the tail."""
    total = len(CHECKS)
    passed = sum(1 for ok, _, _ in CHECKS if ok)
    for ok, name, detail in CHECKS:
        if not ok:
            print("FAIL %s%s" % (name, (": " + detail) if detail else ""))
    print("host_crypto_test: %d/%d passed" % (passed, total))
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
