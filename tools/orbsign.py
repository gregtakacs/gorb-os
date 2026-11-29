#!/usr/bin/env python3
"""orbsign.py — the signer, and the reference checker, of every K1 signature.

    orbsign.py key-id PEM                                     print the key id
    orbsign.py sign-image --key PRIV [--key PRIV2 ...] IN OUT  1-3 SBv2 blocks (release RSA-3072)
    orbsign.py verify-image --keys-dir DIR FILE
    orbsign.py sign-app --key PRIV IN OUT                     role from the key type
    orbsign.py verify-app --keys-dir DIR FILE
    orbsign.py sign-sums --key PRIV --tag TAG SUMS OUT        sha256sums.txt.sig
    orbsign.py verify-sums --keys-dir DIR --tag TAG SUMS SIG
    orbsign.py sign-bundle --key PRIV [--key PRIV2 ...] IN.zip OUT.zip
    orbsign.py verify-bundle --keys-dir DIR ZIP
    orbsign.py image-version FILE

The rules and the one-line verdicts are docs/signing.md; the C twin
(main/sign/orb_sig.c) and this file are held to the same vectors by
tools/host_sig_test.py, and the vectors in tests/fixtures/k1/ are what the site
(orb-os-net) checks its own implementation against. A private key is only ever
read here — it is never printed, copied or written anywhere.

verify-image's bytes are espsecure-compatible: the SBv2 block layout, the
little-endian bignums, PSS-SHA256 with an exact 32-byte salt over the image
digest, all as `espsecure.py sign_data --version 2` writes them (cross-checked
both ways by the host suite).
"""
import argparse
import base64
import hashlib
import json
import os
import posixpath
import re
import struct
import sys
import zipfile
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import orbapp  # noqa: E402  (parse_header: the container the trailer hangs off)

from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa, utils  # noqa: E402

SECTOR = 4096
BLOCK = 1216
SB_MAGIC = 0xE7
SB_VERSION_RSA = 0x02
SB_VERSION_ECDSA = 0x03
IMG_MAGIC = 0xE9
MAX_SEGMENTS = 16
APP_DESC_OFF = 32           # esp_app_desc_t sits right after the first segment header
APP_VER_OFF = APP_DESC_OFF + 16
APP_DESC_MAGIC = 0xABCD5432
TRAILER_MAGIC = b"ORBSIG01"
TRAILER_MIN = 120           # header(4) + one P-256 record(36+64) + footer(16)
TRAILER_MAX = 1700          # header(4) + four release records(4*420) + footer(16)
MSG_PRELUDE = b"orbapp-sig-v1\n"
PAID_PRELUDE = b"orbapp-paid-v1\n"     # M1f: the same record, signed over the paid message
LICENCE_PRELUDE = b"orbapp-licence-v1\n"
HOLDER_PRELUDE = b"orb-holder-v1\n"
LIC_FIXED = 119                       # ver kind issued holder slug_len key_id sig, slug apart
SLUG_RE = re.compile(r"\A[a-z0-9_-]{1,31}\Z")
SUMS_PRELUDE = b"orb-release-sums-v1\n"
HEX64 = re.compile(r"\A[0-9a-f]{64}\Z")
SIG_KEYS = {"format", "alg", "key", "sig"}

ROLE_NAMES = {1: "release", 2: "app", 3: "fleet"}


class Fail(Exception):
    """A refusal of the argv, not a verdict: exit 1 with the sentence."""


class Verdict(Exception):
    """A checker's answer: (word, why, role, key_id)."""

    def __init__(self, word, why="", role=0, key_id=b"", paid=False):
        self.word, self.why, self.role, self.key_id = word, why, role, key_id
        self.paid = paid
        super().__init__(word)


def align4096(n):
    return (n + SECTOR - 1) & ~(SECTOR - 1)


def load_public(path):
    """(cryptography key, SPKI DER) of a PEM PUBLIC KEY file, or a Fail."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        raise Fail("%s: cannot read (%s)" % (path, e.strerror))
    try:
        key = serialization.load_pem_public_key(raw)
    except Exception:
        raise Fail("%s: not a PEM public key" % path)
    der = key.public_bytes(serialization.Encoding.DER,
                           serialization.PublicFormat.SubjectPublicKeyInfo)
    return key, der


def load_private(path):
    try:
        with open(path, "rb") as f:
            key = serialization.load_pem_private_key(f.read(), None)
    except OSError as e:
        raise Fail("%s: cannot read (%s)" % (path, e.strerror))
    except Exception:
        raise Fail("%s: not a PEM private key" % path)
    if not isinstance(key, (rsa.RSAPrivateKey, ec.EllipticCurvePrivateKey)):
        raise Fail("%s: signing wants an RSA or EC private key" % path)
    return key


def spki_der(key):
    return key.public_key().public_bytes(serialization.Encoding.DER,
                                         serialization.PublicFormat.SubjectPublicKeyInfo)


def key_id_of_der(der):
    return hashlib.sha256(der).digest()


def _der_len(n):
    if n < 0x80:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(b)]) + b


def spki_rsa_der(n, e):
    """SubjectPublicKeyInfo DER for RSA public key (n, e) — the form a key id
    hashes, byte-identical to cryptography's own RSA public_bytes()."""
    def int_der(x):
        b = x.to_bytes((x.bit_length() + 7) // 8 or 1, "big")
        if b[0] & 0x80:
            b = b"\x00" + b
        return b"\x02" + _der_len(len(b)) + b
    pub = b"\x30" + _der_len(len(seq := int_der(n) + int_der(e))) + seq
    alg = (b"\x30\x0d\x06\x09\x2a\x86\x48\x86\xf7\x0d\x01\x01\x01"
           b"\x05\x00")                      # rsaEncryption, NULL params
    inner = b"\x03" + _der_len(len(pub) + 1) + b"\x00" + pub
    return b"\x30" + _der_len(len(alg) + len(inner)) + alg + inner


def load_role_keys(keys_dir):
    """[(role, der, key)] over DIR/{release,app,fleet}/*.pem in name order — the
    shape make_trusted_keys.py compiles into the orb."""
    out = []
    for i, role in enumerate(("release", "app", "fleet")):
        d = os.path.join(keys_dir, role)
        if not os.path.isdir(d):
            continue
        for n in sorted(os.listdir(d)):
            if not n.endswith(".pem"):
                continue
            key, der = load_public(os.path.join(d, n))
            out.append((i + 1, der, key))
    return out


def fmt_verdict(v):
    if v.word == "ok":
        return "ok %s %s%s" % (ROLE_NAMES[v.role], v.key_id.hex(), " paid" if v.paid else "")
    if v.word in ("unsigned", "untrusted"):
        return v.word
    return "%s: %s" % (v.word, v.why)




# ---- the dispatcher: every check through one code path (orb_cmd) ------------
#
# The host suite and the vectors call THIS; the CLI is a thin print/exit shell
# over it, so the tested path and the shipped path are the same path.


def _read(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError as e:
        raise Fail("%s: cannot read (%s)" % (path, e.strerror))


def _flag(argv, name):
    if name in argv:
        i = argv.index(name)
        if i + 1 == len(argv):
            raise Fail("%s wants a value" % name)
        return argv[i + 1]
    return None


def _rest(argv, *flags):
    out, i = [], 0
    while i < len(argv):
        if argv[i] in flags:
            i += 2
            continue
        out.append(argv[i])
        i += 1
    return out


def verify_image(data, keys):
    """The full docs/signing.md §2 check over bytes; returns a Verdict."""
    return fw_check(data, keys)


def verify_app(data, keys, slug=None, version=None):
    """The full docs/signing.md §3 check over bytes; returns a Verdict."""
    return app_check(data, keys, slug, version)


def verify_sum(sums_bytes, sig_bytes, tag, keys):
    return sums_check(sums_bytes, sig_bytes, tag, keys)


def orb_cmd(sub, argv, cwd=None):
    """Run one subcommand; returns (exit_code, stdout_text) or raises Fail.
    Verdicts print their one line; Fail is the caller's to report."""
    def path(p):
        return os.path.join(cwd, p) if cwd and not os.path.isabs(p) else p

    if sub == "key-id":
        if len(argv) != 1:
            raise Fail("key-id wants one PEM")
        _, der = load_public(path(argv[0]))
        return 0, key_id_of_der(der).hex() + "\n"

    if sub == "image-version":
        if len(argv) != 1:
            raise Fail("image-version wants one file")
        name, ver = image_version(_read(path(argv[0])))
        return 0, "%s %s\n" % (name, ver)

    if sub in ("verify-image", "verify-app"):
        kd = _flag(argv, "--keys-dir")
        files = _rest(argv, "--keys-dir")
        if len(files) != 1:
            raise Fail("%s wants --keys-dir DIR and one file" % sub)
        data = _read(path(files[0]))
        keys = load_role_keys(path(kd) if kd else "keys")
        if sub == "verify-image":
            v = verify_image(data, keys)
        else:
            v = verify_app(data, keys)
        return (0 if v.word == "ok" else 3 if v.word == "unsigned" else 1), \
            fmt_verdict(v) + "\n"

    if sub == "verify-sums":
        kd = _flag(argv, "--keys-dir")
        tag = _flag(argv, "--tag")
        files = _rest(argv, "--keys-dir", "--tag")
        if len(files) != 2 or tag is None:
            raise Fail("verify-sums wants --keys-dir DIR --tag TAG SUMS SIG")
        v = verify_sum(_read(path(files[0])), _read(path(files[1])), tag,
                       load_role_keys(path(kd) if kd else "keys"))
        return (0 if v.word == "ok" else 3 if v.word == "unsigned" else 1), \
            fmt_verdict(v) + "\n"

    if sub in ("sign-image", "sign-app"):
        keys = _all_flags(argv, "--key")
        paid = "--paid" in argv
        if paid and sub != "sign-app":
            raise Fail("--paid marks an app, not an image")
        files = _rest([a for a in argv if a != "--paid"], "--key")
        if len(keys) == 0 or len(files) != 2:
            raise Fail("%s wants --key PRIV [more] [--paid] IN OUT" % sub)
        if sub == "sign-image":
            n = sign_image(path(files[0]), path(files[1]), keys)
        else:
            n = sign_app(path(files[0]), path(files[1]), keys, paid=paid)
        return 0, "%s: %d signature record%s\n" % (sub, n, "" if n == 1 else "s")

    if sub == "sign-sums":
        key = _flag(argv, "--key")
        tag = _flag(argv, "--tag")
        files = _rest(argv, "--key", "--tag")
        if not key or tag is None or len(files) != 2:
            raise Fail("sign-sums wants --key PRIV --tag TAG SUMS SIG")
        sign_sums(path(files[0]), path(files[1]), key, tag)
        return 0, ""

    if sub == "sign-bundle":
        keys = _all_flags(argv, "--key")
        files = _rest(argv, "--key")
        if len(keys) == 0 or len(files) != 2:
            raise Fail("sign-bundle wants --key PRIV [more] IN.zip OUT.zip")
        n = sign_bundle(path(files[0]), path(files[1]), keys)
        return 0, "sign-bundle: %d signature record%s\n" % (n, "" if n == 1 else "s")

    if sub == "verify-bundle":
        kd = _flag(argv, "--keys-dir")
        files = _rest(argv, "--keys-dir")
        if len(files) != 1:
            raise Fail("verify-bundle wants --keys-dir DIR ZIP")
        v = verify_bundle(_bundle_read(path(files[0])),
                          load_role_keys(path(kd) if kd else "keys"))
        return (0 if v.word == "ok" else 3 if v.word == "unsigned" else 1), \
            fmt_verdict(v) + "\n"

    if sub == "holder-of":
        if len(argv) != 1:
            raise Fail("holder-of wants one account id")
        return 0, holder_of(argv[0]).hex() + "\n"

    if sub == "sign-licence":
        key = _flag(argv, "--key")
        slug = _flag(argv, "--slug")
        holder = _flag(argv, "--holder")
        issued = _flag(argv, "--issued")
        if not key or slug is None or holder is None or issued is None or \
                len(_rest(argv, "--key", "--slug", "--holder", "--issued")) != 0:
            raise Fail("sign-licence wants --key PRIV --slug SLUG --holder HEX32 --issued N")
        if not re.fullmatch(r"[0-9a-f]{32}", holder) or not re.fullmatch(r"[0-9]{1,10}", issued):
            raise Fail("--holder is 32 lower-case hex and --issued a number")
        return 0, b64url(sign_licence(load_private(path(key)), slug, bytes.fromhex(holder),
                                      int(issued))) + "\n"

    if sub == "verify-licence":
        kd = _flag(argv, "--keys-dir")
        files = _rest(argv, "--keys-dir")
        if len(files) != 1:
            raise Fail("verify-licence wants --keys-dir DIR FILE")
        text = _read(path(files[0])).decode("ascii", "replace").strip()
        try:
            v = licence_check(b64url_strict(text), load_role_keys(path(kd) if kd else "keys"))
        except Verdict as e:
            v = e
        return (0 if v.word == "ok" else 1), fmt_licence(v) + "\n"

    raise Fail("unknown subcommand %s" % sub)


def _all_flags(argv, name):
    return [argv[i + 1] for i, a in enumerate(argv) if a == name and i + 1 < len(argv)]


def version_order(installed, incoming):
    """Python twin of orb_version_order (the C is authoritative): the same
    grammar, the same precedence, and "older" for the downgrade check."""
    if installed and installed == incoming:
        return "identical"
    c = ver_cmp(installed, incoming)
    if c is not None and c < 0:
        return "newer"
    if c is not None and c > 0:
        return "older"
    return "ask"


# ---- the version order, mirrored (docs/signing.md §5) ------------------------
#
# The authority is main/sign/orb_version.c; this mirror exists so the reference
# checker applies the identical rule and tools/host_sig_test.py can hold the
# two to the same table. Grammar: v MAJOR.MINOR.PATCH [-pre] [+build], each
# number `0` or 1-5 digits without a leading zero, pre-release identifiers
# dot-separated (numeric without a leading zero, or [0-9A-Za-z-]+ holding at
# least one letter or dash), build identifiers dot-separated [0-9A-Za-z-]+, at
# most 31 bytes total. Precedence is the port of version.go Compare/comparePre.

_VER_NUM = re.compile(r"\A(?:0|[1-9][0-9]{0,4})\Z")
_VER_NUMID = re.compile(r"\A[0-9]+\Z")
_VER_ALPHA = re.compile(r"\A[0-9A-Za-z-]+\Z")
_VER_INT_MAX = 2147483647


def _ver_ident_ok(i):
    """semver pre-release identifier: numeric without leading zero, or one
    containing a letter or a dash."""
    if not i or not _VER_ALPHA.match(i):
        return False
    if _VER_NUMID.match(i):
        return _VER_NUM.match(i) is not None
    return True


def ver_parse(stamp):
    """((n1, n2, n3), [pre-identifiers]) for a parseable stamp, else None."""
    if not isinstance(stamp, str) or not stamp or len(stamp) > 31 \
            or not stamp.startswith("v"):
        return None
    s = stamp[1:]
    plus = s.find("+")
    if plus >= 0:
        build = s[plus + 1:]
        s = s[:plus]
        if not build or not all(i and _VER_ALPHA.match(i) for i in build.split(".")):
            return None
    pre = []
    dash = s.find("-")
    if dash >= 0:
        pre = s[dash + 1:].split(".")
        s = s[:dash]
        if not all(_ver_ident_ok(i) for i in pre):
            return None
    nums = s.split(".")
    if len(nums) != 3 or not all(_VER_NUM.match(n) for n in nums):
        return None
    if any(int(n) > _VER_INT_MAX for n in nums):
        return None
    return (int(nums[0]), int(nums[1]), int(nums[2])), pre


def _ver_cmp_ident(a, b):
    """version.go identifierEqual + the numeric-below-alphanumeric rule."""
    an, bn = _VER_NUMID.match(a) is not None, _VER_NUMID.match(b) is not None
    if an and bn:
        ai, bi = int(a), int(b)
        return (ai > bi) - (ai < bi)
    if an != bn:
        return -1 if an else 1          # numeric identifiers rank lower
    return (a > b) - (a < b)            # byte compare, ASCII


def ver_compare_pre(a, b):
    """version.go comparePre: -1, 0, 1; None if either side is unparsed."""
    if a is None or b is None:
        return None
    if not a and not b:
        return 0
    if not a:
        return 1                        # a release outranks any pre-release
    if not b:
        return -1
    for x, y in zip(a, b):
        c = _ver_cmp_ident(x, y)
        if c:
            return c
    return (len(a) > len(b)) - (len(a) < len(b))


def ver_cmp(a, b):
    """Precedence of two parseable stamps: -1/0/1, or None if either is not a
    stamp (orb_version_cmp's -1)."""
    pa, pb = ver_parse(a), ver_parse(b)
    if pa is None or pb is None:
        return None
    if pa[0] != pb[0]:
        return -1 if pa[0] < pb[0] else 1
    return ver_compare_pre(pa[1], pb[1])


def ver_order(installed, incoming):
    """orb_version_order's three words: newer | identical | ask."""
    if installed and installed == incoming:
        return "identical"              # byte-equal and non-empty
    c = ver_cmp(installed, incoming)
    if c is not None and c < 0:
        return "newer"                  # strict precedence: it installs
    return "ask"                        # older, a differently-built same
                                        # release, or no parse: the knob


# ---- the CLI shell: print, exit codes, nothing else --------------------------

_USAGE = """usage: orbsign.py COMMAND ...
  key-id PEM | sign-image|sign-app [--key PRIV]... [--keys-dir DIR] IN OUT
  sign-bundle [--key PRIV]... IN.zip OUT.zip | verify-bundle --keys-dir DIR ZIP
  verify-image|verify-app|verify-sums --keys-dir DIR FILE
  sign-sums --key PRIV --tag TAG SUMS SIG | image-version FILE"""


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(_USAGE)
        return 0 if argv else 2
    sub, rest = argv[0], argv[1:]
    try:
        code, out = orb_cmd(sub, rest)
    except Verdict as v:  # checkers raise their refusal; print it as the line
        line = fmt_verdict(v)
        print(line)
        return 3 if v.word == "unsigned" else 1
    except Fail as f:
        print("orbsign: %s" % f, file=sys.stderr)
        return 1
    sys.stdout.write(out)
    return code



# ---- the shared checks: image, app message, sums message (docs/signing.md §2-4)

def fw_check(data, keys, installed_version=None):
    """docs/signing.md §2 over the bytes `data` with `keys` [(role, der, pub)]:
    returns Verdict(ok, role=1, key_id) or raises the refusal one; every present
    block naming a trusted release key is verified, and none may fail.
    A block's key id is the SHA-256 of the SPKI DER built from its own n and e."""
    length = image_len(data)
    signed_len = align4096(length)
    if len(data) == length or (len(data) == signed_len and all(b == 0xFF for b in data[length:])):
        raise Verdict("unsigned", "the image carries no signature sector")
    if len(data) == signed_len + SECTOR:
        extra = data[signed_len:]
        if all(b == 0xFF for b in extra):
            raise Verdict("unsigned", "the image carries no signature sector")
    else:
        d = len(data) - (signed_len + SECTOR)
        raise Verdict("malformed", "the image is %d byte%s %s than its signed length"
                      % (abs(d), "" if abs(d) == 1 else "s",
                         "longer" if d > 0 else "shorter"))
    digest = hashlib.sha256(data[:signed_len]).digest()
    release = [(role, der, pub) for role, der, pub in keys if role == 1]
    saw_block = False
    win = None
    for blk in (data[signed_len + b * BLOCK: signed_len + (b + 1) * BLOCK]
                for b in range(3)):
        if len(blk) < BLOCK or blk[0] != SB_MAGIC:
            continue
        if struct.unpack_from("<I", blk, 1196)[0] != (zlib.crc32(blk[:1196]) & 0xFFFFFFFF):
            raise Verdict("damaged", "a signature block is damaged (checksum mismatch)")
        if blk[1] != SB_VERSION_RSA:
            continue  # a present block from a key type no orb can trust for firmware
        saw_block = True
        n = int.from_bytes(blk[36:36 + 384], "little")
        e = struct.unpack_from("<I", blk, 420)[0]
        if e != 65537 or n.bit_length() != 3072:
            continue  # not a key this orb could ever trust; check no more of this block
        sig = blk[812:812 + 384][::-1]
        kid = key_id_of_der(spki_rsa_der(n, e))
        for role, der, pub in release:
            if key_id_of_der(der) != kid:
                continue
            pn = pub.public_numbers()
            if pn.n != n or pn.e != e:
                raise Verdict("tampered", "the block's RSA key differs from the trusted key")
            if blk[4:36] != digest:
                raise Verdict("tampered", "the signature does not match the image")
            if not verify_public(pub, digest, sig):
                raise Verdict("tampered", "the signature does not match the image")
            if win is None:
                win = Verdict("ok", role=1, key_id=kid)
    if win is not None:
        return win
    if saw_block:
        raise Verdict("untrusted", "signed by a release key this orb does not trust")
    raise Verdict("unsigned", "the image carries no signature block")


def verify_public(pub, digest, sig):
    """True when `sig` verifies over `digest` with `pub` (PSS-SHA256 salt 32 for
    RSA, raw r||s with ASN.1 re-encode for P-256, both Prehashed)."""
    try:
        if isinstance(pub, ec.EllipticCurvePublicKey):
            if len(sig) != 64:
                return False
            r = int.from_bytes(sig[:32], "big")
            s = int.from_bytes(sig[32:64], "big")
            if r == 0 or s == 0:
                return False
            pub.verify(_der_rs(r, s), digest, ec.ECDSA(utils.Prehashed(hashes.SHA256())))
            return True
        if len(sig) != 384:
            return False
        pub.verify(sig, digest, _pss_verifier(), utils.Prehashed(hashes.SHA256()))
        return True
    except Exception:
        return False


def _pss_verifier():
    return padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=32)


def _der_rs(r, s):
    # minimal DER, as `cryptography` requires: a fixed 32-byte encoding keeps a zero top
    # byte, and that rejects about 1 valid signature in 128 as tampered
    return utils.encode_dss_signature(r, s)


# ---- images: the length walk and the SBv2 sector (docs/signing.md §2) --------

def image_len(data):
    """The image length as the bootloader reads it — the same walk as
    orb_sig_fw_image_len. Verdict(malformed) on anything that is not an image."""
    if len(data) < 24:
        raise Verdict("malformed", "the file is too short to hold an image header")
    if data[0] != IMG_MAGIC:
        raise Verdict("malformed", "not an ESP image (magic 0x%02x)" % data[0])
    seg_count = data[1]
    if seg_count == 0:
        raise Verdict("malformed", "the header declares no segments")
    if seg_count > MAX_SEGMENTS:
        raise Verdict("malformed", "the header declares %d segments, more than %d"
                      % (seg_count, MAX_SEGMENTS))
    if data[23] > 1:
        raise Verdict("malformed", "the image header's hash_appended byte is neither 0 nor 1")
    pos = 24
    for _ in range(seg_count):
        if len(data) - pos < 8:
            raise Verdict("malformed", "a segment runs past the end of the file")
        dlen = struct.unpack_from("<I", data, pos + 4)[0]
        if dlen > len(data) - pos - 8:
            raise Verdict("malformed", "a segment runs past the end of the file")
        pos += 8 + dlen
    if data[23] == 1:
        if len(data) - pos < 32:
            raise Verdict("malformed", "the image is missing its appended hash")
        pos += 32
    pad = ((pos + 1 + 15) & ~15) - pos  # the checksum byte, last, on a padded 16-line
    if pad > len(data) - pos:
        raise Verdict("malformed", "the file ends before the image's checksum byte")
    return pos + pad


def _rsa_parts(private):
    """(n, e, rinv, mdash) of an RSA-3072 e=65537 key: rinv = R^2 mod n with
    R = 2^3072, mdash = -n^-1 mod 2^32 — the fields espsecure writes."""
    nums = private.private_numbers()
    n = nums.public_numbers.n
    e = nums.public_numbers.e
    if n.bit_length() != 3072 or e != 65537:
        raise Fail("signing an image wants an RSA-3072 e=65537 release key")
    rinv = pow(1 << 3072, 2, n)
    mdash = (-pow(n, -1, 1 << 32)) & 0xFFFFFFFF
    return n, e, rinv, mdash


def build_block(private, pub_der, digest, version=SB_VERSION_RSA):
    """One 1216-byte SBv2 RSA block over `digest`, byte-for-byte what
    espsecure.py sign_data --version 2 writes: little-endian n/rinv/sig,
    e at 420, mdash at 808, CRC32 of the first 1196 bytes at 1196, 16 zero pad."""
    n, e, rinv, mdash = _rsa_parts(private)
    body = bytearray(1196)
    body[0] = SB_MAGIC
    body[1] = version
    body[4:36] = digest
    body[36:36 + 384] = n.to_bytes(384, "little")
    struct.pack_into("<I", body, 420, e)
    body[424:424 + 384] = rinv.to_bytes(384, "little")
    struct.pack_into("<I", body, 808, mdash)
    sig = private.sign(digest, _pss_verifier(), utils.Prehashed(hashes.SHA256()))
    body[812:812 + 384] = sig[::-1]
    crc = zlib.crc32(bytes(body)) & 0xFFFFFFFF
    return bytes(body) + struct.pack("<I", crc) + b"\x00" * 16


def image_version(data):
    """(project_name, version) from the embedded esp_app_desc_t, or Verdict."""
    if len(data) < APP_VER_OFF + 32:
        raise Verdict("malformed", "the image is too short to hold an app descriptor")
    if struct.unpack_from("<I", data, APP_DESC_OFF)[0] != APP_DESC_MAGIC:
        raise Verdict("malformed", "no app descriptor at the start of the first segment")
    name = data[APP_DESC_OFF + 8: APP_DESC_OFF + 40].split(b"\0")[0]
    ver = data[APP_VER_OFF: APP_VER_OFF + 32].split(b"\0")[0]
    if not ver or any(c > 0x7E or c < 0x20 for c in ver):
        raise Verdict("malformed", "the app descriptor's version field is not printable")
    return name.decode("latin-1"), ver.decode("latin-1")


# ---- apps: the signature trailer (docs/signing.md §3) -------------------------

def parse_app_trailer(data):
    """(body_len, [(role, alg, sig_len, key_id, sig)]) for a file with a
    well-formed trailer; Verdict(unsigned) with no magic, Verdict(damaged) for
    a trailer that is there and is not one."""
    n = len(data)
    if n < 16 or data[n - 8:] != TRAILER_MAGIC:
        raise Verdict("unsigned", "no signature trailer")
    block_len = struct.unpack_from("<I", data, n - 16)[0]
    crc = struct.unpack_from("<I", data, n - 12)[0]
    if block_len < TRAILER_MIN or block_len > TRAILER_MAX or block_len >= n:
        raise Verdict("damaged", "the trailer block is %d bytes, not a trailer length"
                      % block_len)
    tr = data[n - block_len:]
    if (zlib.crc32(tr[:-16]) & 0xFFFFFFFF) != crc:
        raise Verdict("damaged", "the trailer's checksum does not match its bytes")
    count = tr[0]
    if count < 1 or count > 4:
        raise Verdict("damaged", "the trailer holds %d signature records" % count)
    if tr[1] or tr[2] or tr[3]:
        raise Verdict("damaged", "the trailer's reserved bytes are not zero")
    recs = []
    pos = 4
    for _ in range(count):
        if pos + 36 > block_len - 16:
            raise Verdict("damaged", "the records run past the trailer")
        role, alg = tr[pos], tr[pos + 1]
        sig_len = struct.unpack_from("<H", tr, pos + 2)[0]
        if pos + 36 + sig_len > block_len - 16:
            raise Verdict("damaged", "the records run past the trailer")
        if (role, alg, sig_len) not in ((1, 1, 384), (2, 2, 64)):
            raise Verdict("damaged", "a signature record names no rule we know "
                          "(role %d alg %d len %d)" % (role, alg, sig_len))
        recs.append((role, alg, sig_len, bytes(tr[pos + 4:pos + 36]),
                     bytes(tr[pos + 36:pos + 36 + sig_len])))
        pos += 36 + sig_len
    if pos != block_len - 16:
        raise Verdict("damaged", "the records do not fill the trailer")
    return n - block_len, recs


def app_trailer_parse(data):
    """(body_len, records) — the harness view of a signed app."""
    return parse_app_trailer(data)


def app_message(slug, version, body, paid=False):
    """The exact signed message bytes (docs/signing.md §3; paid: M1f, §3's paid message)."""
    return ((PAID_PRELUDE if paid else MSG_PRELUDE) + slug.encode("latin-1") + b"\n" + version.encode("latin-1")
            + b"\n" + hashlib.sha256(body).hexdigest().encode("ascii") + b"\n")


def build_trailer(records):
    """records [(role, alg, sig_len, key_id32, sig)] -> trailer bytes."""
    body = bytes([len(records), 0, 0, 0])
    for role, alg, sig_len, kid, sig in records:
        body += struct.pack("<BBH", role, alg, sig_len) + kid + sig
    block_len = len(body) + 16
    crc = zlib.crc32(body) & 0xFFFFFFFF
    return body + struct.pack("<II", block_len, crc) + TRAILER_MAGIC


def sign_message(key, message):
    """The record's sig bytes for `message`: PSS-SHA256(salt 32) over its
    SHA-256 for RSA, raw r||s (32+32 big-endian) for P-256."""
    digest = hashlib.sha256(message).digest()
    if isinstance(key, ec.EllipticCurvePrivateKey):
        der = key.sign(digest, ec.ECDSA(utils.Prehashed(hashes.SHA256())))
        r, s = utils.decode_dss_signature(der)
        return r.to_bytes(32, "big") + s.to_bytes(32, "big")
    return key.sign(digest, _pss_verifier(), utils.Prehashed(hashes.SHA256()))


def verify_message(pub, message, sig):
    """True when `sig` (record form) is pub's signature over `message`."""
    return verify_public(pub, hashlib.sha256(message).digest(), sig)


def app_check(data, keys, slug=None, version=None):
    """docs/signing.md §3's check over the bytes: raises/returns the Verdict.
    Records whose key id names no trusted key OF ITS ROLE are skipped; the
    first trusted record that verifies wins, one that fails is tampered."""
    body_len, recs = parse_app_trailer(data)
    body = data[:body_len]
    try:
        hdr = orbapp.parse_header(bytes(body))
    except (ValueError, KeyError):
        raise Verdict("damaged", "the body holds no .orbapp header")
    if slug is None:
        slug, version = hdr["slug"], hdr["version"]
    elif slug != hdr["slug"] or (version or "") != hdr["version"]:
        raise Verdict("tampered", "the claimed identity is not the header's own")
    msg = app_message(hdr["slug"], hdr["version"], body)
    paid_msg = app_message(hdr["slug"], hdr["version"], body, paid=True)
    win = None
    paid = False
    for role, alg, sig_len, kid, sig in recs:
        for krole, der, pub in keys:
            if krole != role or key_id_of_der(der) != kid:
                continue
            if verify_message(pub, msg, sig):
                pass
            elif role == 2 and verify_message(pub, paid_msg, sig):
                paid = True          # M1f: only an app-role record can carry the paid mark
            else:
                raise Verdict("tampered", "the signature does not match the app")
            if win is None:
                win = Verdict("ok", role=role, key_id=kid)
    if win is not None:
        win.paid = paid
        return win
    return Verdict("unsigned", "no record from a key this orb trusts")


def sign_app(in_path, out_path, key_paths, paid=False):
    """Strip a well-formed trailer (refuse a damaged one), append one record
    per key — role from the key type: RSA-3072 release, P-256 app. paid (M1f):
    sign the paid message; app keys only, a release key never marks an app paid."""
    with open(in_path, "rb") as f:
        data = f.read()
    try:
        body_len, _ = parse_app_trailer(data)
        data = data[:body_len]
    except Verdict as v:
        if v.word == "damaged":
            raise Fail("%s: refusing to sign over a damaged trailer" % in_path)
    hdr = orbapp.parse_header(data)  # Fail if this body is not a container
    msg = app_message(hdr["slug"], hdr["version"], data, paid=paid)
    recs = []
    for path in key_paths:
        key = load_private(path)
        der = spki_der(key)
        if paid and isinstance(key, rsa.RSAPrivateKey):
            raise Fail("%s: only an app key (P-256) signs a paid app" % path)
        if isinstance(key, rsa.RSAPrivateKey):
            if key.private_numbers().public_numbers.n.bit_length() != 3072 or \
               key.private_numbers().public_numbers.e != 65537:
                raise Fail("%s: release app signatures want RSA-3072 e=65537" % path)
            rec = (1, 1, 384, key_id_of_der(der), sign_message(key, msg))
        else:
            rec = (2, 2, 64, key_id_of_der(der), sign_message(key, msg))
        recs.append(rec)
    with open(out_path, "wb") as f:
        f.write(data + build_trailer(recs))
    return len(recs)


# ---- M1f licences (docs/signing.md §6) ----------------------------------------

def holder_of(account_id):
    """The 16-byte account tag a licence names: sha256("orb-holder-v1\n" + id)[0:16]."""
    return hashlib.sha256(HOLDER_PRELUDE + account_id.encode("utf-8")).digest()[:16]


def licence_message(slug, holder, issued):
    """The exact bytes a licence signature covers."""
    return (LICENCE_PRELUDE + slug.encode("ascii") + b"\n" + holder.hex().encode("ascii")
            + b"\n" + str(issued).encode("ascii") + b"\n")


def b64url(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def b64url_strict(text):
    """Decode unpadded base64url, refusing anything a canonical encoder would not write."""
    if not isinstance(text, str) or not re.fullmatch(r"[A-Za-z0-9_-]*", text) or len(text) % 4 == 1:
        raise Verdict("malformed", "the licence is not base64url")
    raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    if b64url(raw) != text:
        raise Verdict("malformed", "the licence is not canonical base64url")
    return raw


def sign_licence(key, slug, holder, issued):
    """The licence bytes (docs/signing.md §6) for one app and one holder, signed by `key`."""
    if not SLUG_RE.match(slug):
        raise Fail("%r is not an app slug" % slug)
    if len(holder) != 16 or not 0 <= issued <= 0xFFFFFFFF:
        raise Fail("a holder is 16 bytes and issued a u32")
    if not isinstance(key, ec.EllipticCurvePrivateKey):
        raise Fail("only an app key (P-256) signs a licence")
    kid = key_id_of_der(spki_der(key))
    sig = sign_message(key, licence_message(slug, holder, issued))
    return (bytes([1, 1]) + struct.pack("<I", issued) + holder + bytes([len(slug)])
            + slug.encode("ascii") + kid + sig)


def licence_check(raw, keys):
    """Parse and verify licence bytes; returns Verdict("ok") carrying .slug .holder .issued,
    or raises the refusal: malformed, unknown, untrusted, tampered."""
    if len(raw) < LIC_FIXED + 1 or len(raw) > LIC_FIXED + 31:
        raise Verdict("malformed", "the licence is not a licence's length")
    if raw[0] != 1 or raw[1] != 1:
        raise Verdict("unknown", "the licence is a format or kind this build does not read")
    issued = struct.unpack_from("<I", raw, 2)[0]
    holder = raw[6:22]
    n = raw[22]
    if len(raw) != LIC_FIXED + n:
        raise Verdict("malformed", "the licence's length is not its slug's")
    slug = raw[23:23 + n].decode("latin-1")
    if not SLUG_RE.match(slug):
        raise Verdict("malformed", "the licence names no app slug")
    kid = raw[23 + n:55 + n]
    sig = raw[55 + n:]
    for krole, der, pub in keys:
        if krole == 2 and key_id_of_der(der) == kid:
            if not verify_message(pub, licence_message(slug, holder, issued), sig):
                raise Verdict("tampered", "the licence's signature does not match it")
            v = Verdict("ok", role=2, key_id=kid)
            v.slug, v.holder, v.issued = slug, holder, issued
            return v
    raise Verdict("untrusted", "the licence is signed by a key this orb does not trust for apps")


def fmt_licence(v):
    if v.word == "ok":
        return "ok %s %s %d %s" % (v.slug, v.holder.hex(), v.issued, v.key_id.hex())
    return "%s: %s" % (v.word, v.why)


# ---- release sums (docs/signing.md §4) ---------------------------------------

def sums_message(tag, sums_bytes):
    """The exact signed message bytes (docs/signing.md §4)."""
    return (SUMS_PRELUDE + tag.encode("latin-1") + b"\n"
            + hashlib.sha256(sums_bytes).hexdigest().encode("ascii") + b"\n")


def sign_sums(sums_path, out_path, key_path, tag):
    key = load_private(key_path)
    if not isinstance(key, rsa.RSAPrivateKey):
        raise Fail("sums are signed with a release RSA key")
    der = spki_der(key)
    with open(sums_path, "rb") as f:
        sums = f.read()
    sig = sign_message(key, sums_message(tag, sums))
    obj = {"format": 1, "alg": "rsa-pss-sha256", "key": key_id_of_der(der).hex(),
           "sig": base64.b64encode(sig).decode("ascii")}
    with open(out_path, "wb") as f:
        f.write((json.dumps(obj, separators=(",", ":")) + "\n").encode("ascii"))


def sums_check(sums_bytes, sig_bytes, tag, keys):
    """The .sig file's rules are part of the verdict: anything that is not one
    well-formed signature object is malformed, before any crypto."""
    if len(sig_bytes) > 4096:
        raise Verdict("malformed", "the signature file is %d bytes, over 4096"
                      % len(sig_bytes))
    text = sig_bytes.decode("latin-1")
    if text.endswith("\n"):
        text = text[:-1]
    if "\n" in text:
        raise Verdict("malformed", "the signature file is not one JSON object")
    try:
        obj = json.loads(text)
    except ValueError:
        raise Verdict("malformed", "the signature file is not JSON")
    if not isinstance(obj, dict) or set(obj) != SIG_KEYS:
        raise Verdict("malformed", "the signature file is not one object with the "
                                   "four keys format, alg, key and sig")
    if obj["format"] != 1 or obj["alg"] != "rsa-pss-sha256":
        raise Verdict("malformed", "the signature says format %r alg %r, we sign 1 "
                                   "rsa-pss-sha256" % (obj["format"], obj["alg"]))
    kid = obj["key"]
    if not isinstance(kid, str) or not HEX64.match(kid):
        raise Verdict("malformed", "the key id is not 64 lowercase hex characters")
    b64 = obj["sig"]
    if not isinstance(b64, str):
        raise Verdict("malformed", "the signature is not a string")
    try:
        sig = base64.b64decode(b64, validate=True)
    except Exception:
        raise Verdict("malformed", "the signature is not standard base64")
    if base64.b64encode(sig).decode("ascii") != b64 or len(sig) != 384:
        raise Verdict("malformed", "the signature is not canonical base64 of 384 bytes")
    for role, der, pub in keys:
        if role != 1 or key_id_of_der(der).hex() != kid:
            continue
        if not verify_public(pub, hashlib.sha256(sums_message(tag, sums_bytes)).digest(),
                             sig):
            raise Verdict("tampered", "the signature does not match the sums")
        return Verdict("ok", role=1, key_id=bytes.fromhex(kid))
    return Verdict("untrusted", "the signature names no trusted release key")


def sign_image(in_path, out_path, key_paths):
    """IN must be an unsigned image (image_len bytes, or that plus 0xFF pad up
    to the sector); OUT = signed region + one sector with one block per key."""
    with open(in_path, "rb") as f:
        data = bytearray(f.read())
    length = image_len(bytes(data))
    pad_to = align4096(length)
    if len(data) > pad_to:
        raise Fail("already signed; sign the unsigned build")
    if len(data) < length:
        raise Fail("the file is shorter than its own image length")
    if len(data) > length and bytes(data[length:]).strip(b"\xff"):
        raise Fail("the file holds bytes past the image where the pad should be")
    data += b"\xff" * (pad_to - len(data))
    digest = hashlib.sha256(bytes(data[:pad_to])).digest()
    sector = bytearray(b"\xff" * SECTOR)
    for i, kpath in enumerate(key_paths):
        if i == 3:
            raise Fail("an image carries at most three signature blocks")
        key = load_private(kpath)
        if not isinstance(key, rsa.RSAPrivateKey):
            raise Fail("sign-image takes release RSA private keys only")
        der = spki_der(key)
        blk = build_block(key, der, digest)
        sector[i * BLOCK:i * BLOCK + BLOCK] = blk
    with open(out_path, "wb") as f:
        f.write(bytes(data) + bytes(sector))
    return len(key_paths)


# ---- release bundles: sign the app member in place (docs/signing.md §2 in a zip)

PLAN_NAME = "flash.json"           # the release plan member (orb-firmware.sh, flashjson.go)
MANIFEST_NAME = "flasher_args.json"
IMAGE_DIR = "images/"
APP_MEMBER_BASE = "gorb-os.bin"    # firmware.AppImage's name pick
APP_OFFSET = 0x20000               # the ota_0 slot from partitions.csv
TOP_FILES = (PLAN_NAME, MANIFEST_NAME)


def _member_offset_value(text):
    try:
        return int(str(text).strip().lower(), 16)
    except ValueError:
        return None


def _check_member_path(name):
    """orb-firmware.sh's check_member_path, as a Fail: a bundle whose member
    escapes the archive is not a firmware release, signed or not."""
    if not name:
        raise Fail("the bundle carries a member with no name at all")
    if name.startswith("/"):
        raise Fail("the bundle carries the absolute member path %r" % name)
    if "\\" in name or ":" in name:
        raise Fail("the bundle carries the member path %r, which is not a POSIX path" % name)
    if name.endswith("/"):
        clean = posixpath.normpath(name)
        if clean != "images" and not clean.startswith(IMAGE_DIR):
            raise Fail("the bundle holds the directory %s outside %s" % (name, IMAGE_DIR))
        return
    if posixpath.normpath(name) != name:
        raise Fail("the bundle carries the member path %r, which points out of the directory it names" % name)
    if name not in TOP_FILES and not name.startswith(IMAGE_DIR):
        raise Fail("the bundle holds the member %s outside %s, where the release file keeps its images" % (name, IMAGE_DIR))


def _bundle_read(path):
    """[(ZipInfo, bytes)] in archive order, refused clean: no duplicate names, no
    escaping paths. The reader keeps the infos because the writer must mirror them."""
    try:
        zf = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as e:
        raise Fail("%s: not a readable firmware bundle (%s)" % (path, e))
    out, seen = [], set()
    with zf:
        for info in zf.infolist():
            if info.filename in seen:
                raise Fail("%s: holds the member %s twice, so one name means two different files"
                           % (path, info.filename))
            seen.add(info.filename)
            _check_member_path(info.filename)
            try:
                blob = zf.read(info)
            except (zipfile.BadZipFile, EOFError) as e:
                raise Fail("%s: member %s does not unpack cleanly (%s)" % (path, info.filename, e))
            out.append((info, blob))
    if not out:
        raise Fail("%s: holds no members at all" % path)
    return out


def _member_rel(rel):
    """bundleKey's cleaning: a manifest path made into the member it names."""
    clean = posixpath.normpath(str(rel).replace("\\", "/").lstrip("/"))
    while clean.startswith("../"):
        clean = clean[len("../"):]
    return IMAGE_DIR + clean


def _bundle_manifest_entries(members):
    """[(member_name, offset)] from the bundle's own plan, flash.json first and the
    manifest second — the same two sources firmware.AppImage consults for offsets."""
    data = {info.filename: blob for info, blob in members}
    raw = data.get(PLAN_NAME)
    if raw is not None:
        try:
            doc = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as e:
            raise Fail("%s does not parse: %s" % (PLAN_NAME, e))
        images = None
        if isinstance(doc, dict) and isinstance(doc.get("plans"), dict):
            for plan in doc["plans"].values():
                if isinstance(plan, dict) and isinstance(plan.get("images"), list):
                    images = plan["images"]
                    break
        if images is not None:
            out = []
            for entry in images:
                if isinstance(entry, dict) and isinstance(entry.get("file"), str):
                    out.append((entry["file"], _member_offset_value(entry.get("offset"))))
            return out
    raw = data.get(MANIFEST_NAME)
    if raw is None:
        return None
    try:
        man = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise Fail("%s does not parse: %s" % (MANIFEST_NAME, e))
    files = man.get("flash_files") if isinstance(man, dict) else None
    if not isinstance(files, dict):
        return None
    return [(_member_rel(rel), _member_offset_value(off)) for off, rel in files.items()]


def _pick_app(members):
    """The app member's name, the way firmware.AppImage picks it: by name, with the
    ota_0 offset as the tiebreak — and, unlike the hub, a refusal when neither pick
    answers with exactly one member."""
    names = [info.filename for info, _ in members]
    named = [n for n in names if posixpath.basename(n) == APP_MEMBER_BASE]
    if len(named) > 1:
        raise Fail("the bundle holds %s and %s: two app images, and one bundle flashes one app"
                   % (named[0], named[1]))
    if named:
        return named[0]
    entries = _bundle_manifest_entries(members) or []
    at_app = sorted({n for n, off in entries if off == APP_OFFSET})
    if len(at_app) == 1:
        return at_app[0]
    if len(at_app) > 1:
        raise Fail("the bundle places %s and %s both at 0x%x: the app image is ambiguous"
                   % (at_app[0], at_app[1], APP_OFFSET))
    raise Fail("the bundle holds no app image: no member named %s and none at 0x%x"
               % (APP_MEMBER_BASE, APP_OFFSET))


def _signed_app(app, key_paths):
    """sign_image's exact recipe over the app member's bytes."""
    data = bytearray(app)
    length = image_len(bytes(data))
    pad_to = align4096(length)
    if len(data) > pad_to:
        raise Fail("the bundle's app image is already signed; sign the unsigned build")
    if len(data) < length:
        raise Fail("the bundle's app image is shorter than its own image length")
    if len(data) > length and bytes(data[length:]).strip(b"\xff"):
        raise Fail("the bundle's app image holds bytes past the image where the pad should be")
    data += b"\xff" * (pad_to - len(data))
    digest = hashlib.sha256(bytes(data[:pad_to])).digest()
    sector = bytearray(b"\xff" * SECTOR)
    for i, kpath in enumerate(key_paths):
        if i == 3:
            raise Fail("an app image carries at most three signature blocks")
        key = load_private(kpath)
        if not isinstance(key, rsa.RSAPrivateKey):
            raise Fail("sign-bundle takes release RSA private keys only")
        sector[i * BLOCK:i * BLOCK + BLOCK] = build_block(key, spki_der(key), digest)
    return bytes(data) + bytes(sector)


def _rewrite_flash_json(raw, app_name, app):
    """The existing plan with every size and sha256 that names the app member
    replaced — both plans, nothing else moved."""
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise Fail("%s does not parse, so its claims cannot be updated: %s" % (PLAN_NAME, e))
    plans = doc.get("plans") if isinstance(doc, dict) else None
    if not isinstance(plans, dict):
        raise Fail("%s declares no plans, so it records nothing to update" % PLAN_NAME)
    size, sha = len(app), hashlib.sha256(app).hexdigest()
    seen = 0
    for plan in plans.values():
        images = plan.get("images") if isinstance(plan, dict) else None
        if not isinstance(images, list):
            continue
        for entry in images:
            if isinstance(entry, dict) and entry.get("file") == app_name:
                entry["size"] = size
                entry["sha256"] = sha
                seen += 1
    if not seen:
        raise Fail("%s names no %s, so the signed app would sit under a plan that ignores it"
                   % (PLAN_NAME, app_name))
    return (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _manifest_claims(man, app_name):
    """[(size, sha256)] the manifest records about the app member, None for a field
    it does not record. IDF flasher_args.json names images under role keys with
    file/image and may carry size and sha256 beside them; a manifest that records
    neither (this repo's built-ins) claims nothing."""
    claims = []
    if not isinstance(man, dict):
        return claims
    base = posixpath.basename(app_name)
    for value in man.values():
        if not isinstance(value, dict):
            continue
        named = value.get("file") or value.get("image")
        if named not in (app_name, base):
            continue
        claims.append((value.get("size"), value.get("sha256")))
    return claims


def _rewrite_manifest(raw, app_name, app):
    """The manifest with the digests and sizes it records for the app member replaced,
    nothing else moved. A manifest that records no such field (IDF's plain
    flash_files form, which is this repo's built-ins) comes back byte-identical."""
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise Fail("%s does not parse, so its claims cannot be updated: %s" % (MANIFEST_NAME, e))
    size, sha = len(app), hashlib.sha256(app).hexdigest()
    changed = False
    for value in doc.values() if isinstance(doc, dict) else ():
        if not isinstance(value, dict):
            continue
        named = value.get("file") or value.get("image")
        if named not in (app_name, posixpath.basename(app_name)):
            continue
        if "size" in value and value["size"] != size:
            value["size"] = size
            changed = True
        if "sha256" in value and value["sha256"] != sha:
            value["sha256"] = sha
            changed = True
    if not changed:
        return raw
    return (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def sign_bundle(in_path, out_path, key_paths):
    """IN.zip's app image member, signed with sign-image's rules, written back into
    a copy of the bundle: same members, same order, same per-member compression,
    same fixed dates, and every size or digest the bundle itself records for that
    member — in flash.json when the bundle carries one, in the manifest wherever it
    states them — telling the truth about the signed bytes. A bundle without
    flash.json (the built-in one) gains no member: a plan this tool invented would
    be a plan the hub's own reader could only deny. Nothing is ever added or removed."""
    members = _bundle_read(in_path)
    app_name = _pick_app(members)
    data = {info.filename: blob for info, blob in members}
    signed = _signed_app(data[app_name], key_paths)
    data[app_name] = signed
    if PLAN_NAME in data:
        data[PLAN_NAME] = _rewrite_flash_json(data[PLAN_NAME], app_name, signed)
    if MANIFEST_NAME in data:
        data[MANIFEST_NAME] = _rewrite_manifest(data[MANIFEST_NAME], app_name, signed)
    with zipfile.ZipFile(out_path, "w") as out:
        for info, _ in members:
            zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            zi.compress_type = info.compress_type
            zi.external_attr = info.external_attr
            zi.create_system = info.create_system
            zi.create_version = info.create_version
            out.writestr(zi, data[info.filename])
    return len(key_paths)


def _plan_claims(members, app_name):
    """[(size, sha256)] the plan states about the app member, both plans included."""
    data = {info.filename: blob for info, blob in members}
    raw = data.get(PLAN_NAME)
    if raw is None:
        return []
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise Verdict("malformed", "%s does not parse (%s)" % (PLAN_NAME, e))
    plans = doc.get("plans") if isinstance(doc, dict) else None
    if not isinstance(plans, dict):
        raise Verdict("malformed", "%s declares no plans" % PLAN_NAME)
    claims = []
    for plan in plans.values():
        images = plan.get("images") if isinstance(plan, dict) else None
        if not isinstance(images, list):
            continue
        for entry in images:
            if isinstance(entry, dict) and entry.get("file") == app_name:
                claims.append((entry.get("size"), entry.get("sha256")))
    return claims


def verify_bundle(members, keys):
    """The app member under verify-image's rules, plus every size or digest the
    bundle itself records for it — the plan's when it carries one, the manifest's
    wherever it states them: a signed app under a stale digest is a bundle lying
    about itself."""
    app_name = _pick_app(members)
    data = {info.filename: blob for info, blob in members}
    blob = data[app_name]
    v = fw_check(blob, keys)
    size, sha = len(blob), hashlib.sha256(blob).hexdigest()
    claims = [(PLAN_NAME, c) for c in _plan_claims(members, app_name)]
    raw = data.get(MANIFEST_NAME)
    if raw is not None:
        try:
            man = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as e:
            raise Verdict("malformed", "%s does not parse (%s)" % (MANIFEST_NAME, e))
        claims += [(MANIFEST_NAME, c) for c in _manifest_claims(man, app_name)]
    for source, (claim_size, claim_sha) in claims:
        if claim_size is not None and claim_size != size:
            raise Verdict("tampered", "%s says %s is %r bytes and the member beside it is %d"
                          % (source, app_name, claim_size, size))
        if claim_sha is not None and claim_sha != sha:
            raise Verdict("tampered", "%s says %s is sha256 %s and the member beside it digests to %s"
                          % (source, app_name, claim_sha, sha))
    return v


def verify_bundle_path(zip_path, keys_dir):
    return verify_bundle(_bundle_read(zip_path), load_role_keys(keys_dir))


if __name__ == "__main__":
    sys.exit(main())
