#!/usr/bin/env python3
"""orbauth.py — K2's four primitives and the pairing/signing rules, in Python (design §1–§5).

Two jobs, one file. It is the SDK's caller side for a signed request, and it is the reference
every other side is tested against: `python3 apps/sdk/orbauth.py --vectors` writes
tests/fixtures/k2-auth-vectors.json, the one vector file the C (k2-2), the page's JS (k2-5) and
the hub's Go (k2-6) tests read, so the four cannot drift. Python's stdlib has no elliptic curve
at all and apps/sdk/ vendors nothing, which is why X25519 is the agreement here as it is on the
orb: a Montgomery ladder over ints is thirty lines (design §1).

    from orbauth import keypair, commit, code, pair_secret, sign, unwrap, Clock

Stdlib only, Python 3.9+, and nothing in it reads the network or the disk.

The design is orb-os-net ruling 55; docs/specs/k2-design.md is the contract. A caller pairs
(commit a key, reveal it, show the 6 digits, wait for the knob), derives a 32-byte secret the
network never carries, and then signs every request over method, target, body hash, the orb's
time, a fresh nonce, the orb's boot id and its own caller id.
"""
import hashlib
import hmac
import json
import os
import sys
import time

# The labels are their ASCII bytes with no terminator (design §3, §5).
CODE_LABEL = b"GORB-CODE-1"
PAIR_LABEL = b"GORB-PAIR-1"
WRAP_LABEL = b"GORB-WRAP-1"
INVITE_LABEL = b"GORB-INVITE-1"   # wm-1 §2.3: the domain the invite proof is HMAC'd under
SIG_PREFIX = b"GORB-HMAC-1"
BEARER_PREFIX = "orbk_"

P25519 = 2**255 - 19


def _clamp(scalar: bytes) -> int:
    """decodeScalar25519: the low three bits of byte 0 go, the top bit of byte 31 goes, the one
    under it is set. Little-endian, as RFC 7748 reads it. The caller's bytes are not touched."""
    b = bytearray(scalar)
    b[0] &= 248
    b[31] &= 127
    b[31] |= 64
    return int.from_bytes(b, "little")


def x25519(scalar: bytes, u: bytes) -> bytes:
    """RFC 7748 X25519(scalar, u): the always-form Montgomery ladder with a conditional swap, so
    the arithmetic is the same whatever the secret bit is. Any 32 bytes are a valid public key;
    the all-zero shared secret a low-order u gives comes out all zero and is the caller's to
    refuse (design §1)."""
    if len(scalar) != 32 or len(u) != 32:
        raise ValueError("x25519 takes 32 bytes")
    k = _clamp(scalar)
    x_1 = int.from_bytes(bytes(u[:31] + bytes([u[31] & 0x7F])), "little") % P25519
    x_2, z_2 = 1, 0                       # the point at infinity
    x_3, z_3 = x_1, 1
    swap = 0
    for t in range(254, -1, -1):
        k_t = (k >> t) & 1
        swap ^= k_t
        if swap:                          # the ladder's only reaction to a secret bit
            x_2, x_3 = x_3, x_2
            z_2, z_3 = z_3, z_2
        swap = k_t
        a = (x_2 + z_2) % P25519
        aa = a * a % P25519
        b = (x_2 - z_2) % P25519
        bb = b * b % P25519
        e = (aa - bb) % P25519
        c = (x_3 + z_3) % P25519
        d = (x_3 - z_3) % P25519
        da = d * a % P25519
        cb = c * b % P25519
        x_3 = pow(da + cb, 2, P25519)
        z_3 = x_1 * pow(da - cb, 2, P25519) % P25519
        x_2 = aa * bb % P25519
        z_2 = e * (aa + 121665 * e) % P25519
    if swap:
        x_2, x_3 = x_3, x_2
        z_2, z_3 = z_3, z_2
    if z_2 == 0:                          # a low-order key: the answer is all zeros
        return bytes(32)
    return (x_2 * pow(z_2, P25519 - 2, P25519) % P25519).to_bytes(32, "little")


def x25519_base(scalar: bytes) -> bytes:
    """The public key of a private key: X25519(scalar, 9)."""
    return x25519(scalar, bytes([9]) + bytes(31))


def keypair() -> tuple:
    """(sk, pk) from the OS's random source. Nothing is clamped here: x25519 clamps on the way
    in, so a fresh 32 bytes is already a usable private key."""
    sk = os.urandom(32)
    return sk, x25519_base(sk)


def commit(pk: bytes) -> str:
    """The commitment sent before the orb's key is known: hex SHA-256(pk), lower case (§3)."""
    return hashlib.sha256(pk).hexdigest()


def code(pk_caller: bytes, pk_orb: bytes) -> str:
    """The 6 digits both screens show (§3 step 3): the first four bytes of
    SHA-256("GORB-CODE-1" || pkC || pkO) as a big-endian uint32, mod 1 000 000."""
    h = hashlib.sha256(CODE_LABEL + pk_caller + pk_orb).digest()
    return "%06d" % (int.from_bytes(h[:4], "big") % 1000000)


def pair_secret(shared: bytes, pk_caller: bytes, pk_orb: bytes) -> bytes:
    """The 32-byte secret both sides derive and neither sends (§3 step 5). An all-zero shared is
    a low-order key and is refused, as the orb refuses it."""
    if len(shared) != 32 or not any(shared):
        raise ValueError("that key cannot be used")
    return hashlib.sha256(PAIR_LABEL + shared + pk_caller + pk_orb).digest()


def canonical(method: str, target: str, body_sha_hex: str, time_s: int, nonce_hex: str,
              boot_hex: str, caller_hex: str) -> bytes:
    """The eight lines the signature covers, joined by \n with no trailing newline (§4)."""
    return b"\n".join((
        SIG_PREFIX,
        method.upper().encode("ascii"),
        target.encode("ascii"),
        body_sha_hex.encode("ascii"),
        str(time_s).encode("ascii"),
        nonce_hex.encode("ascii"),
        boot_hex.encode("ascii"),
        caller_hex.encode("ascii"),
    ))


def sign(secret: bytes, method: str, target: str, body: bytes, time_s: int, nonce_hex: str,
         boot_hex: str, caller_hex: str) -> dict:
    """The six X-Orb-* headers for one request, including the body's own hash so a swapped body
    fails before a byte of it is read (§4)."""
    body_sha = hashlib.sha256(body if body else b"").hexdigest()
    can = canonical(method, target, body_sha, time_s, nonce_hex, boot_hex, caller_hex)
    return {
        "X-Orb-Caller": caller_hex,
        "X-Orb-Boot": boot_hex,
        "X-Orb-Time": str(time_s),
        "X-Orb-Nonce": nonce_hex,
        "X-Orb-Body": body_sha,
        "X-Orb-Sig": hmac.new(secret, can, hashlib.sha256).hexdigest(),
    }


def unwrap(wrapped_hex, creator_secret: bytes, key_id_hex: str, nonce_hex: str) -> bytes:
    """A new key's secret out of the `wrapped` the orb answers with (§5). The mask is
    SHA-256("GORB-WRAP-1" || the creator's secret || the id's 16 hex chars || the nonce's 32),
    and XOR is its own inverse, so wrap and unwrap are this one function. The first argument is
    the 64 hex chars as the orb sends them, or those 32 bytes already decoded."""
    wrapped = bytes.fromhex(wrapped_hex) if isinstance(wrapped_hex, str) else bytes(wrapped_hex)
    mask = hashlib.sha256(WRAP_LABEL + creator_secret + key_id_hex.encode("ascii")
                          + nonce_hex.encode("ascii")).digest()
    if len(wrapped) != len(mask):
        raise ValueError("a wrapped key is 32 bytes")
    return bytes(a ^ b for a, b in zip(wrapped, mask))


wrap = unwrap       # XOR is its own inverse: this one call both wraps a key and unwraps it


def unwrap16(wrapped_hex, creator_secret: bytes, invite_id_hex: str, nonce_hex: str) -> bytes:
    """A pairing invite out of the `wrapped` that POST /api/v1/pair/invite answers with (W4,
    docs/specs/wm-design.md §2.1). The mask is §5's — SHA-256("GORB-WRAP-1" || the minter's
    secret || the invite id's 16 hex chars || the nonce's 32) — cut to the 16 bytes an invite is,
    and XOR is its own inverse, so wrapping and unwrapping are this one function. A wrong secret,
    another request's nonce or another invite's id gives other bytes, which is the point: the
    answer is worthless to anything that cannot read its owner's list."""
    wrapped = bytes.fromhex(wrapped_hex) if isinstance(wrapped_hex, str) else bytes(wrapped_hex)
    mask = hashlib.sha256(WRAP_LABEL + creator_secret + invite_id_hex.encode("ascii")
                          + nonce_hex.encode("ascii")).digest()[:16]
    if len(wrapped) != len(mask):
        raise ValueError("a wrapped invite is 16 bytes")
    return bytes(a ^ b for a, b in zip(wrapped, mask))


wrap16 = unwrap16   # as above: one call both wraps an invite and undoes it


def invite_proof(invite: bytes, pair_id: bytes, pk_caller: bytes, pk_orb: bytes,
                 name: str) -> bytes:
    """The `proof` an invited reveal carries (§2.2): HMAC-SHA256 keyed by the 16 invite bytes,
    over the label, this pairing's id, both public keys and the name as begin carried it. The
    name is in it because the name is what a human is being asked to trust, and both keys are in
    it because a proof worth nothing to another handshake is worth nothing at all. The reveal
    sends it as 64 hex characters; the hexing is the caller's."""
    if len(invite) != 16 or len(pair_id) != 8 or len(pk_caller) != 32 or len(pk_orb) != 32:
        raise ValueError("an invite is 16 bytes, a pair id 8, and each public key 32")
    return hmac.new(invite, INVITE_LABEL + pair_id + pk_caller + pk_orb + name.encode("utf-8"),
                    hashlib.sha256).digest()


def bearer_header(key_id_hex: str, secret: bytes) -> str:
    """Authorization: Bearer orbk_<id16>_<secret64> — replayable by anyone who watches the LAN,
    which is why the orb lets it reach only the control routes (§5)."""
    return "Bearer " + BEARER_PREFIX + key_id_hex + "_" + secret.hex()


class Clock:
    """The orb's clock as a caller sees it (§4): offset = its epoch minus our local now, and its
    boot id, both from GET /api/v1/status. Sign with now(); after a 401 stale_time or stale_boot,
    sync again and retry once with a fresh nonce."""

    def __init__(self) -> None:
        self.offset = 0
        self.boot = ""

    def sync(self, status: dict) -> None:
        if status.get("epoch") is not None:
            self.offset = int(status["epoch"]) - int(time.time())
        if status.get("boot") is not None:
            self.boot = str(status["boot"])

    def now(self) -> int:
        return int(time.time()) + self.offset


def _vec_sha(msg: bytes) -> dict:
    return {"msg": msg.hex(), "out": hashlib.sha256(msg).hexdigest()}


def _vec_hmac(key: bytes, msg: bytes) -> dict:
    return {"key": key.hex(), "msg": msg.hex(),
            "out": hmac.new(key, msg, hashlib.sha256).hexdigest()}


def vectors() -> dict:
    """Every answer the other sides check themselves against: the vectors design §1 names, plus
    one of each protocol value from §3 to §5. Deterministic — the private keys are hashes of
    fixed strings, never random — so the file this writes is stable across machines and runs."""
    alice_sk = bytes.fromhex("77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a")
    bob_sk = bytes.fromhex("5dab087e624a8a4b79e17f8b83800ee66f3bb1292618b6fd1c2f8b27ff88e0eb")
    nine = bytes([9]) + bytes(31)
    alice_pk, bob_pk = x25519_base(alice_sk), x25519_base(bob_sk)
    sk_caller = hashlib.sha256(b"k2 vector caller").digest()
    sk_orb = hashlib.sha256(b"k2 vector orb").digest()
    pk_caller, pk_orb = x25519_base(sk_caller), x25519_base(sk_orb)
    shared = x25519(sk_orb, pk_caller)
    secret = pair_secret(shared, pk_caller, pk_orb)
    nonce = "00112233445566778899aabbccddeeff"
    boot = "0f1e2d3c4b5a69788796a5b4c3d2e1f0"
    caller = "a1b2c3d4e5f60718"
    key_id = "0123456789abcdef"
    key_secret = hashlib.sha256(b"k2 vector key").digest()
    body = b'{"tz":"UTC"}'
    time_s = 1763450000
    hdr = sign(secret, "POST", "/api/v1/config", body, time_s, nonce, boot, caller)
    can = canonical("POST", "/api/v1/config", hdr["X-Orb-Body"], time_s, nonce, boot, caller)
    return {
        "sha256": [_vec_sha(m) for m in (b"", b"abc", b"a" * 55, b"a" * 56, b"a" * 63,
                                        b"a" * 64, b"a" * 65, b"a" * 1000)],
        "hmac": [_vec_hmac(b"Jefe", b"what do ya want for nothing?"),
                 _vec_hmac(b"\x0b" * 100, b"The quick brown fox jumps over the lazy dog"),
                 _vec_hmac(b"Jefe", b"")],
        "x25519": [
            {"scalar": alice_sk.hex(), "u": nine.hex(), "out": alice_pk.hex()},
            {"scalar": bob_sk.hex(), "u": nine.hex(), "out": bob_pk.hex()},
            {"scalar": alice_sk.hex(), "u": bob_pk.hex(), "out": x25519(alice_sk, bob_pk).hex()},
            {"scalar": bob_sk.hex(), "u": alice_pk.hex(), "out": x25519(bob_sk, alice_pk).hex()},
        ],
        "pairing": {"sk_caller": sk_caller.hex(), "pk_caller": pk_caller.hex(),
                    "sk_orb": sk_orb.hex(), "pk_orb": pk_orb.hex(),
                    "commit": commit(pk_caller), "code": code(pk_caller, pk_orb),
                    "shared": shared.hex(), "secret": secret.hex()},
        # wm-1 §7: the invite carry-on, frozen. The wrap reads the invite's id, not the pair's,
        # and the proof covers the pair (id, both keys, the name) with the invite as its key —
        # different inputs from the wrap vector's throughout, so neither can stand for the other.
        "invite": (lambda iv, iid, inonce, iname: {
            "invite": iv.hex(), "invite_id": iid, "nonce": inonce,
            "creator_secret": secret.hex(), "pair_id": "1122334455667788",
            "pk_caller": pk_caller.hex(), "pk_orb": pk_orb.hex(), "name": iname,
            "wrapped": wrap16(iv, secret, iid, inonce).hex(),
            "proof": invite_proof(iv, bytes.fromhex("1122334455667788"), pk_caller, pk_orb,
                                  iname).hex(),
            "expires": 120})(bytes.fromhex("00112233445566778899aabbccddeeff"),
                             "0f0e0d0c0b0a0908", "ffeeddccbbaa99887766554433221100",
                             "Kitchen phone"),
        "sign": {"secret": secret.hex(), "method": "POST", "target": "/api/v1/config",
                 "body": body.hex(), "body_sha": hdr["X-Orb-Body"], "time": time_s,
                 "nonce": nonce, "boot": boot, "caller": caller,
                 "canonical": can.decode("ascii"), "sig": hdr["X-Orb-Sig"]},
        "wrap": {"creator_secret": secret.hex(), "key_id": key_id, "nonce": nonce,
                 "key_secret": key_secret.hex(),
                 "wrapped": unwrap(key_secret.hex(), secret, key_id, nonce).hex()},
        "bearer": {"key_id": key_id, "secret": secret.hex(),
                   "header": bearer_header(key_id, secret)},
    }


def main(argv: list) -> int:
    if len(argv) > 1 and argv[1] in ("-h", "--help"):
        sys.stdout.write(__doc__ + "\n")
        return 0
    if len(argv) > 1 and argv[1] == "--vectors":
        sys.stdout.write(json.dumps(vectors(), indent=1, sort_keys=True) + "\n")
        return 0
    sys.stderr.write("usage: orbauth.py [--vectors | --help]\n")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
