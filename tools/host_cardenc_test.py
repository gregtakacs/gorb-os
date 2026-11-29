#!/usr/bin/env python3
"""host_cardenc_test.py — M1f's card encryption (main/sign/orb_cardenc.c).

The shipped file compiles here with host gcc against IDF's mbedTLS (host_sig_test.py's
build) and main/net/orb_crypto.c, and every file it writes or reads is checked against a
Python twin on another AES-GCM (the `cryptography` package), so the format in
docs/specs/m1f-licence-design.md §3.2 is pinned from both sides:

  - round trips at 1, 4095, 4096, 4097, 8192 and 100 000 bytes; C and Python write the
    same bytes for the same salt and nonce, and each reads the other's;
  - H2: a file made for another orb (another MAC), or for another app, is OTHER_ORB, and
    nothing of it is decrypted;
  - H17: a flipped ciphertext or tag byte, a swapped chunk, a file cut at a chunk boundary
    (its header made to agree), an edited nonce, ver / chunk_log2 / reserved, a size that
    is not the header's, plain_len past the ceiling: DAMAGED;
  - the positioned reader returns exactly the plaintext at every offset tried, and refuses
    a read past the end.

Run:  python3 tools/host_cardenc_test.py               (rc 0 = pass)
      python3 tools/host_cardenc_test.py --mutations   (proves the checks bite)
"""
import hashlib
import hmac
import os
import random
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "main", "sign", "orb_cardenc.c")
CRYPTO_C = os.path.join(ROOT, "main", "net", "orb_crypto.c")
sys.path.insert(0, HERE)
import host_sig_test  # noqa: E402  mbedtls_lib()

from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: E402

DRIVER = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "orb_cardenc.h"

static void unhex(const char *s, uint8_t *o, size_t n) { for (size_t i = 0; i < n; i++) sscanf(s + 2 * i, "%2hhx", &o[i]); }
static const char *word(orb_enc_result_t r)
{
    return r == ORB_ENC_OK ? "ok" : r == ORB_ENC_OTHER_ORB ? "other_orb" : r == ORB_ENC_DAMAGED ? "damaged"
         : r == ORB_ENC_IO ? "io" : "nomem";
}
static uint8_t *slurp(const char *p, long *n)
{
    FILE *f = fopen(p, "rb"); if (!f) return NULL;
    fseek(f, 0, SEEK_END); *n = ftell(f); fseek(f, 0, SEEK_SET);
    uint8_t *b = malloc(*n ? *n : 1); if (fread(b, 1, *n, f) != (size_t) *n) { fclose(f); free(b); return NULL; }
    fclose(f); return b;
}
typedef struct { const uint8_t *b; long n; } src_t;
static int rd(void *ctx, uint64_t off, void *dst, size_t n)
{
    src_t *s = ctx;
    if (off > (uint64_t) s->n || n > (uint64_t) s->n - off) return -1;
    memcpy(dst, s->b + off, n); return 0;
}
int main(int argc, char **argv)
{
    uint8_t mac[6], k[32];
    if (argc < 4) return 2;
    unhex(argv[2], mac, 6);
    orb_enc_orb_key(mac, k);
    if (!strcmp(argv[1], "enc") && argc == 8) {          /* enc MAC SLUG SALT NONCE IN OUT */
        uint8_t salt[16], np[8], hdr[ORB_ENC_HDR], ct[ORB_ENC_CHUNK], tag[16];
        long n; uint8_t *p = slurp(argv[6], &n); if (!p) return 2;
        unhex(argv[4], salt, 16); unhex(argv[5], np, 8);
        orb_enc_t e;
        orb_enc_result_t r = orb_enc_begin(&e, k, argv[3], (uint32_t) n, salt, np, hdr);
        if (r) { printf("%s\n", word(r)); return 1; }
        FILE *o = fopen(argv[7], "wb"); fwrite(hdr, 1, sizeof hdr, o);
        for (uint32_t i = 0; i < e.n_chunks; i++) {
            uint32_t len = orb_enc_chunk_len(&e, i);
            r = orb_enc_seal_chunk(&e, i, p + (size_t) i * ORB_ENC_CHUNK, ct, tag);
            if (r) break;
            fwrite(ct, 1, len, o); fwrite(tag, 1, 16, o);
        }
        fclose(o); orb_enc_close(&e); free(p);
        printf("%s\n", word(r)); return r != 0;
    }
    if (!strcmp(argv[1], "dec") && argc == 7) {          /* dec MAC SLUG IN OUT PLAIN_MAX */
        long n; uint8_t *f = slurp(argv[4], &n); if (!f) return 2;
        orb_enc_t e;
        if (n < (long) ORB_ENC_HDR) { printf("damaged\n"); return 1; }
        orb_enc_result_t r = orb_enc_open(&e, k, argv[3], f, (uint64_t) n, (uint32_t) strtoul(argv[6], NULL, 10));
        if (r) { printf("%s\n", word(r)); orb_enc_close(&e); free(f); return 1; }
        uint8_t *pt = malloc(e.plain_len);
        src_t s = { f, n };
        uint8_t ct[ORB_ENC_CHUNK + ORB_ENC_TAG], pc[ORB_ENC_CHUNK];
        orb_enc_reader_t rr; orb_enc_reader_init(&rr, &e, rd, &s, ct, pc);
        r = orb_enc_pread(&rr, 0, pt, e.plain_len);
        if (!r) { FILE *o = fopen(argv[5], "wb"); fwrite(pt, 1, e.plain_len, o); fclose(o); }
        printf("%s\n", word(r)); orb_enc_close(&e); free(pt); free(f); return r != 0;
    }
    if (!strcmp(argv[1], "pread") && argc == 6) {        /* pread MAC SLUG IN "off:n,off:n" */
        long n; uint8_t *f = slurp(argv[4], &n); if (!f) return 2;
        orb_enc_t e;
        orb_enc_result_t r = orb_enc_open(&e, k, argv[3], f, (uint64_t) n, 0xFFFFFFFFu);
        if (r) { printf("%s\n", word(r)); return 1; }
        src_t s = { f, n };
        uint8_t ct[ORB_ENC_CHUNK + ORB_ENC_TAG], pc[ORB_ENC_CHUNK];
        orb_enc_reader_t rr; orb_enc_reader_init(&rr, &e, rd, &s, ct, pc);
        for (char *t = strtok(argv[5], ","); t; t = strtok(NULL, ",")) {
            unsigned long off = strtoul(t, &t, 10), len = strtoul(t + 1, NULL, 10);
            uint8_t *b = malloc(len ? len : 1);
            r = orb_enc_pread(&rr, off, b, len);
            if (r) printf("%s", word(r));
            else for (unsigned long i = 0; i < len; i++) printf("%02x", b[i]);
            printf("\n"); free(b);
        }
        orb_enc_close(&e); free(f); return 0;
    }
    return 2;
}
"""

FAILS = []
CHECKS = [0]


def check(name, ok, detail=""):
    CHECKS[0] += 1
    if not ok:
        FAILS.append("%s%s" % (name, (": " + detail) if detail else ""))


# ---- the Python twin (design §3) -------------------------------------------------

def k_orb(mac):
    return hmac.new(b"gorb-os card key v1", mac, hashlib.sha256).digest()


def k_file(mac, slug, salt):
    return hmac.new(k_orb(mac), b"orbenc-v1\n" + slug.encode() + b"\n" + salt, hashlib.sha256).digest()


def py_enc(mac, slug, salt, nonce, plain):
    key = k_file(mac, slug, salt)
    kcv = hmac.new(key, b"kcv", hashlib.sha256).digest()[:8]
    hdr = b"ORBENC01" + bytes([1, 12, 0, 0]) + struct.pack("<I", len(plain)) + salt + nonce + kcv
    n = (len(plain) + 4095) // 4096
    out = bytearray(hdr)
    g = AESGCM(key)
    for i in range(n):
        out += g.encrypt(nonce + struct.pack(">I", i), plain[i * 4096:(i + 1) * 4096],
                         hdr + bytes([1 if i == n - 1 else 0]))
    return bytes(out)


def py_dec(mac, slug, data):
    hdr = data[:48]
    salt, nonce = hdr[16:32], hdr[32:40]
    plain_len = struct.unpack_from("<I", hdr, 12)[0]
    key = k_file(mac, slug, salt)
    g = AESGCM(key)
    n = (plain_len + 4095) // 4096
    out, off = b"", 48
    for i in range(n):
        ln = min(4096, plain_len - i * 4096) + 16
        out += g.decrypt(nonce + struct.pack(">I", i), data[off:off + ln], hdr + bytes([1 if i == n - 1 else 0]))
        off += ln
    return out


def build(src_text, d):
    libdir, incdir = host_sig_test.mbedtls_lib()
    c = os.path.join(d, "orb_cardenc.c")
    with open(c, "w") as f:
        f.write(src_text)
    drv = os.path.join(d, "drv.c")
    with open(drv, "w") as f:
        f.write(DRIVER)
    exe = os.path.join(d, "drv")
    r = subprocess.run(["gcc", "-std=gnu99", "-Wall", "-Wextra", "-Werror", "-O1",
                        "-Wno-format", "-I", os.path.join(ROOT, "main", "sign"),
                        "-I", os.path.join(ROOT, "main", "net"), "-I", incdir,
                        c, CRYPTO_C, drv, "-L", libdir, "-lmbedcrypto", "-o", exe],
                       capture_output=True, text=True)
    return (exe, "") if r.returncode == 0 else (None, r.stderr[-1500:])


def run(exe, *args):
    try:
        r = subprocess.run([exe] + [str(a) for a in args], capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return "timeout"
    return (r.stdout or "").strip()


MAC = bytes.fromhex("aabbccddeeff")
MAC2 = bytes.fromhex("aabbccddef00")
SALT = bytes(range(16))
NONCE = bytes(range(100, 108))


def cases(exe, d):
    rnd = random.Random(7)
    p = lambda name: os.path.join(d, name)   # noqa: E731
    for size in (1, 4095, 4096, 4097, 8192, 100000):
        plain = bytes(rnd.getrandbits(8) for _ in range(size))
        open(p("in"), "wb").write(plain)
        got = run(exe, "enc", MAC.hex(), "gallery", SALT.hex(), NONCE.hex(), p("in"), p("c.enc"))
        check("enc %d" % size, got == "ok", got)
        c_bytes = open(p("c.enc"), "rb").read()
        py_bytes = py_enc(MAC, "gallery", SALT, NONCE, plain)
        check("C and Python write the same file at %d" % size, c_bytes == py_bytes)
        check("size at %d" % size, len(c_bytes) == 48 + size + 16 * ((size + 4095) // 4096))
        try:
            back = py_dec(MAC, "gallery", c_bytes)
        except Exception as e:      # noqa: BLE001  a twin that cannot read C's file is a failure
            back = repr(e)
        check("python reads C at %d" % size, back == plain)
        open(p("py.enc"), "wb").write(py_bytes)
        got = run(exe, "dec", MAC.hex(), "gallery", p("py.enc"), p("out"), 1 << 24)
        check("C reads Python at %d" % size, got == "ok" and open(p("out"), "rb").read() == plain, got)
    plain = bytes(rnd.getrandbits(8) for _ in range(10000))
    good = py_enc(MAC, "gallery", SALT, NONCE, plain)

    def dec(name, data, want, mac=MAC, slug="gallery", cap=1 << 24):
        open(p("t.enc"), "wb").write(data)
        if os.path.exists(p("out")):
            os.unlink(p("out"))
        got = run(exe, "dec", mac.hex(), slug, p("t.enc"), p("out"), cap)
        check("dec " + name, got == want, "got %r want %r" % (got, want))
        if want != "ok":
            check("dec %s leaves nothing" % name, not os.path.exists(p("out")))

    dec("good", good, "ok")
    dec("H2 another orb", good, "other_orb", mac=MAC2)
    dec("H2 another app", good, "other_orb", slug="radar")
    b = bytearray(good); b[48 + 10] ^= 1
    dec("H17 ciphertext byte", bytes(b), "damaged")
    b = bytearray(good); b[48 + 4096 + 3] ^= 1
    dec("H17 first tag byte", bytes(b), "damaged")
    b = bytearray(good); b[-1] ^= 1
    dec("H17 last tag byte", bytes(b), "damaged")
    c0, c1 = good[48:48 + 4112], good[48 + 4112:48 + 2 * 4112]
    dec("H17 chunks swapped", good[:48] + c1 + c0 + good[48 + 2 * 4112:], "damaged")
    # cut at a chunk boundary and the header made to agree: the last-chunk flag catches it,
    # the kcv still matches (salt untouched)
    hdr = bytearray(good[:48]); struct.pack_into("<I", hdr, 12, 8192)
    dec("H17 cut at a chunk boundary", bytes(hdr) + good[48:48 + 2 * 4112], "damaged")
    dec("H17 cut without the header", good[:48 + 2 * 4112], "damaged")
    dec("one byte short", good[:-1], "damaged")
    dec("one byte long", good + b"\0", "damaged")
    for off, val, name in ((32, 1, "nonce"), (8, 2, "ver 2"), (9, 11, "chunk_log2 11"),
                           (10, 1, "reserved"), (0, ord("X"), "magic")):
        b = bytearray(good)
        b[off] = val if name != "nonce" else b[off] ^ 1
        dec("H17 " + name, bytes(b), "damaged")
        if name != "nonce":           # structure is judged before the key: never "another orb"
            dec("H17 %s, another orb's key" % name, bytes(b), "damaged", mac=MAC2)
    b = bytearray(good); b[16] ^= 1
    dec("salt edited reads as another orb", bytes(b), "other_orb")
    b = bytearray(good); b[40] ^= 1
    dec("kcv edited reads as another orb", bytes(b), "other_orb")
    dec("plain_len past the ceiling", good, "damaged", cap=9999)
    dec("plain_len at the ceiling", good, "ok", cap=10000)
    dec("header only", good[:48], "damaged")
    zero = bytearray(good[:48]); struct.pack_into("<I", zero, 12, 0)
    dec("plain_len 0", bytes(zero), "damaged")
    open(p("t.enc"), "wb").write(good)
    spans = [(0, 1), (0, 10000), (4095, 2), (4096, 4096), (9999, 1), (5000, 0), (123, 7000),
             (4000, 200), (8191, 1809)]
    got = run(exe, "pread", MAC.hex(), "gallery", p("t.enc"),
              ",".join("%d:%d" % s for s in spans) + ",9999:2,10001:0").splitlines()
    for (off, n), line in zip(spans, got):
        check("pread %d+%d" % (off, n), line == plain[off:off + n].hex())
    check("pread past the end is refused", got[len(spans):] == ["damaged", "damaged"], repr(got[len(spans):]))


MUTATIONS = [
    ("    aad[ORB_ENC_HDR] = (uint8_t) (i + 1 == e->n_chunks);", "    aad[ORB_ENC_HDR] = 0;"),
    ("    if (!orb_ct_eq(kcv, hdr + 40, 8)) {", "    if (0) {"),
    ("orb_enc_file_len(plain_len) != file_len)", "0)"),
    ("hdr[8] != 1 || hdr[9] != 12 || hdr[10] || hdr[11])", "hdr[8] != 1 || hdr[9] != 12)"),
    ("    if (plain_len == 0 || plain_len > plain_max ||", "    if (plain_len == 0 ||"),
    ("iv[11] = (uint8_t) i;", "iv[11] = 0;"),
    ("    if (off > r->e->plain_len || n > r->e->plain_len - off) return ORB_ENC_DAMAGED;\n"
     "    while (n) {\n"
     "        const uint32_t i = (uint32_t) (off / ORB_ENC_CHUNK);\n"
     "        const uint32_t in = (uint32_t) (off % ORB_ENC_CHUNK);\n"
     "        const uint32_t len = orb_enc_chunk_len(r->e, i);\n"
     "        if (len == 0) return ORB_ENC_DAMAGED;",
     "    while (n) {\n"
     "        const uint32_t i = (uint32_t) (off / ORB_ENC_CHUNK);\n"
     "        const uint32_t in = (uint32_t) (off % ORB_ENC_CHUNK);\n"
     "        const uint32_t len = orb_enc_chunk_len(r->e, i) + 0 * in;\n"
     "        if (len == 0) break;"),
    ("    orb_hmac_update(&h, slug, sl);", "    ;"),
    ("    orb_hmac_update(&h, salt, 16);", "    ;"),
    ("        memset(plain_out, 0, n);                   /* nothing unauthenticated leaves */\n        return ORB_ENC_DAMAGED;",
     "        return ORB_ENC_OK;"),
]


def one_run(src_text):
    FAILS.clear()
    with tempfile.TemporaryDirectory() as d:
        exe, err = build(src_text, d)
        if exe is None:
            FAILS.append("build: " + err)
            return False
        cases(exe, d)
    return not FAILS


def main(argv):
    src = open(SRC).read()
    ok = one_run(src)
    for f in FAILS:
        print("FAIL", f)
    print("host_cardenc_test: %d checks, %d failed" % (CHECKS[0], len(FAILS)))
    if not ok:
        return 1
    if "--mutations" in argv:
        caught = 0
        for a, b in MUTATIONS:
            if src.count(a) != 1:
                print("mutant anchor missing or repeated: %r" % a[:60])
                return 1
            bit = not one_run(src.replace(a, b))
            caught += bit
            print("%s mutant %r" % ("caught" if bit else "MISSED", a.strip()[:60]))
        print("%d/%d mutants caught" % (caught, len(MUTATIONS)))
        if caught != len(MUTATIONS):
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
