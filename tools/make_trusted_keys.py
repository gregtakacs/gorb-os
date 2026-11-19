#!/usr/bin/env python3
"""make_trusted_keys.py — the compiled-in trusted-key list (docs/signing.md §1).

    make_trusted_keys.py [--keys-dir DIR] [--out FILE]      write main/sign/orb_trusted_keys.c
    make_trusted_keys.py --check  [...]                     exit 1 if FILE is not what DIR generates
    make_trusted_keys.py --release-check [--keys-dir DIR]   exit 1 unless the release role has
                                                           >= 1 key and no key id is a test key

Reads DIR/{release,app,fleet}/*.pem in sorted name order and refuses, with one line
naming the file and the reason and writing nothing: a file not ending `.pem`; anything
outside the three role directories except README.md and .gitkeep files; a file that is
not exactly one PEM `PUBLIC KEY` block; a private key; release not RSA-3072 e=65537;
app/fleet not P-256; more than two keys in a role; the same key twice anywhere. A
malformed key list is a build failure, never a smaller list — that is the whole reason
this file is generated and --checked instead of hand-edited.

The output is deterministic (no timestamps): regenerating from the same directory gives
the same bytes, so --check is a real gate and `keys/` stays the one source of truth.
"""
import hashlib
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ROLES = ("release", "app", "fleet")
ROLE_ENUM = {"release": "ORB_KEY_RELEASE", "app": "ORB_KEY_APP", "fleet": "ORB_KEY_FLEET"}
TEST_KEYS_DIR = os.path.join(ROOT, "tests", "fixtures", "keys")

try:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa, ec
except ImportError:
    sys.exit("make_trusted_keys.py needs the cryptography package (pip install cryptography)")

BEGIN_RE = re.compile(rb"-----BEGIN ([A-Z0-9 ]+)-----")


class Refused(Exception):
    pass


def load_pub(path):
    """The one SubjectPublicKeyInfo DER this file names, or a Refused naming why."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        raise Refused("%s: cannot read (%s)" % (path, e.strerror))
    kinds = [m.group(1).decode() for m in BEGIN_RE.finditer(raw)]
    if any(k.endswith("PRIVATE KEY") for k in kinds):
        raise Refused("%s: a private key does not belong in the trusted list" % path)
    if kinds != ["PUBLIC KEY"]:
        got = ", ".join(kinds) if kinds else "no PEM block"
        raise Refused("%s: exactly one PUBLIC KEY block required, found: %s" % (path, got))
    try:
        key = serialization.load_pem_public_key(raw)
    except Exception:
        raise Refused("%s: PEM PUBLIC KEY block does not parse" % path)
    return key.public_bytes(serialization.Encoding.DER,
                            serialization.PublicFormat.SubjectPublicKeyInfo), key


def check_role(role, key, path):
    if role == "release":
        if not isinstance(key, rsa.RSAPublicKey):
            raise Refused("%s: a release key must be RSA, this is %s" % (path, type(key).__name__))
        if key.key_size != 3072:
            raise Refused("%s: a release key must be RSA-3072, this is RSA-%d" % (path, key.key_size))
        if key.public_numbers().e != 65537:
            raise Refused("%s: a release key must have e=65537, this has e=%d"
                          % (path, key.public_numbers().e))
    else:
        if not isinstance(key, ec.EllipticCurvePublicKey):
            raise Refused("%s: an %s key must be EC P-256, this is %s" % (path, role, type(key).__name__))
        if not isinstance(key.curve, ec.SECP256R1):
            raise Refused("%s: an %s key must be EC P-256, this curve is %s"
                          % (path, role, key.curve.name))


def collect(keys_dir):
    """[(role, path, der)] in output order, after every rule in the module docstring.
    A stray path is refused BEFORE any key is read: the shape rules bite first."""
    if not os.path.isdir(keys_dir):
        raise Refused("%s: no such directory" % keys_dir)
    for dirpath, dirnames, filenames in os.walk(keys_dir):
        del dirnames
        rel = os.path.relpath(dirpath, keys_dir)
        for name in filenames:
            full = name if rel == "." else os.path.join(rel, name)
            parts = full.split(os.sep)
            if name == ".gitkeep":
                continue                       # empty directories keep markers
            if parts[0] not in ROLES:
                if len(parts) == 1 and name == "README.md":
                    continue
                raise Refused("%s: only release/, app/ and fleet/ hold key files"
                              % os.path.join(keys_dir, full))
            if len(parts) != 2:
                raise Refused("%s: role directories hold key files, not directories"
                              % os.path.join(keys_dir, full))
            if not name.endswith(".pem"):
                raise Refused("%s: a key file must end .pem" % os.path.join(keys_dir, full))
    out = []
    seen = {}
    for role in ROLES:
        d = os.path.join(keys_dir, role)
        files = sorted(n for n in os.listdir(d) if n.endswith(".pem")) if os.path.isdir(d) else []
        if len(files) > 2:
            raise Refused("%s: a role holds at most two keys, release/app/fleet for the "
                          "current and the next (docs/signing.md §1)" % d)
        for n in files:
            fpath = os.path.join(d, n)
            der, key = load_pub(fpath)
            check_role(role, key, fpath)
            kid = hashlib.sha256(der).hexdigest()
            if kid in seen:
                raise Refused("%s: the same key is already listed in %s" % (fpath, seen[kid]))
            seen[kid] = fpath
            out.append((role, fpath, der))
    return out


def generate(keys_dir, entries):
    """The whole C file as text, deterministic for the same (dir listing, keys)."""
    rel_dir = os.path.relpath(keys_dir, ROOT).replace(os.sep, "/")
    L = []
    L.append("/* GENERATED by tools/make_trusted_keys.py from %s \u2014 do not edit */" % rel_dir)
    L.append("/* Write: make trusted-keys. Gate: make trusted-keys-check. The list of")
    L.append("   docs/signing.md \u00a71, role order: release, app, fleet. */")
    L.append('#include "orb_trusted_keys.h"')
    if not entries:
        L += ["",
              "/* The list is empty, which is legal: an orb that trusts no release key",
              "   accepts no image over the air. A one-element array keeps the extern",
              "   valid; orb_trusted_keys_n is the word that says there is nothing in it. */",
              "static const uint8_t der_empty[] = { 0x00 };",
              "",
              "const orb_trusted_key_t orb_trusted_keys[] = {",
              "    { ORB_KEY_RELEASE, der_empty, 0, { 0 } }",
              "};",
              "const size_t orb_trusted_keys_n = 0;"]
    else:
        for role, path, der in entries:
            sym = sym_for(role, os.path.basename(path))
            L += ["", "/* %s */" % os.path.basename(path), "static const uint8_t %s[] = {" % sym]
            L += der_lines(der)
            L.append("};")
        L += ["", "const orb_trusted_key_t orb_trusted_keys[] = {"]
        for role, path, der in entries:
            sym = sym_for(role, os.path.basename(path))
            kid = hashlib.sha256(der).digest()
            L.append("    { %s, %s, %d," % (ROLE_ENUM[role], sym, len(der)))
            L.append("      { %s } }," % ",".join("0x%02x" % b for b in kid))
        L += ["};", "const size_t orb_trusted_keys_n = %d;" % len(entries)]
    return "\n".join(L) + "\n"


def sym_for(role, name):
    return "der_%s_%s" % (role, re.sub(r"[^a-z0-9]+", "_", name[:-4].lower()).strip("_"))


def der_lines(der):
    b = ",".join("0x%02x" % x for x in der)
    parts = b.split(",")
    return ["    " + ",".join(parts[i:i + 16]) + ("," if i + 16 < len(parts) else "")
            for i in range(0, len(parts), 16)]


def read_out(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def test_key_ids():
    ids = set()
    for dirpath, _, filenames in os.walk(TEST_KEYS_DIR):
        for name in filenames:
            path = os.path.join(dirpath, name)
            try:
                with open(path, "rb") as f:
                    raw = f.read()
            except OSError:
                continue
            key = None
            try:
                if b"PRIVATE KEY" in raw:
                    key = serialization.load_pem_private_key(raw, None)
                else:
                    key = serialization.load_pem_public_key(raw)
            except Exception:
                continue
            pub = key.public_key() if hasattr(key, "public_key") else key
            der = pub.public_bytes(
                serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
            ids.add(hashlib.sha256(der).hexdigest())
    return ids


def main(argv):
    keys_dir = os.path.join(ROOT, "keys")
    out = os.path.join(ROOT, "main", "sign", "orb_trusted_keys.c")
    mode = "write"
    args = list(argv[1:])
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("--keys-dir", "--out"):
            if i + 1 >= len(args):
                sys.exit("%s wants a value" % a)
            i += 1
            if a == "--keys-dir":
                keys_dir = args[i]
            else:
                out = args[i]
        elif a == "--check":
            mode = "check"
        elif a == "--release-check":
            mode = "release-check"
        else:
            sys.exit("usage: make_trusted_keys.py [--keys-dir DIR] [--out FILE] "
                     "[--check | --release-check]")
        i += 1
    try:
        entries = collect(keys_dir)
    except Refused as e:
        print("make_trusted_keys: %s" % e, file=sys.stderr)
        return 1
    if mode == "release-check":
        if not any(role == "release" for role, _, _ in entries):
            print("make_trusted_keys: %s: the release role holds no key; a release "
                  "that signs nothing is not a release" % keys_dir, file=sys.stderr)
            return 1
        bad = sorted(set(hashlib.sha256(der).hexdigest() for _, _, der in entries) & test_key_ids())
        if bad:
            print("make_trusted_keys: %s: a trusted key is a test key (id %s); test keys "
                  "never go in a release" % (keys_dir, ", ".join(bad)), file=sys.stderr)
            return 1
        print("make_trusted_keys: release-check ok (%d keys)" % len(entries))
        return 0
    text = generate(keys_dir, entries)
    if mode == "check":
        have = read_out(out)
        if have is None:
            print("make_trusted_keys: %s does not exist; run make trusted-keys" % out,
                  file=sys.stderr)
            return 1
        if have != text:
            print("make_trusted_keys: %s is stale or hand-edited; run make trusted-keys"
                  % out, file=sys.stderr)
            return 1
        return 0
    old = read_out(out)
    if old == text:
        return 0
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print("make_trusted_keys: wrote %s (%d keys)" % (out, len(entries)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))


def collect(keys_dir):
    """[(role, path, der)] in output order, after every rule in the module docstring."""
    if not os.path.isdir(keys_dir):
        raise Refused("%s: no such directory" % keys_dir)
    for dirpath, dirnames, filenames in os.walk(keys_dir):
        del dirnames
        rel = os.path.relpath(dirpath, keys_dir)
        for name in sorted(filenames):
            full = name if rel == "." else os.path.join(rel, name)
            parts = full.split(os.sep)
            if parts[0] not in ROLES:
                if len(parts) == 1 and name in ("README.md", ".gitkeep"):
                    continue
                raise Refused("%s: only release/, app/ and fleet/ hold key files"
                              % os.path.join(keys_dir, full))
            if len(parts) != 2:
                raise Refused("%s: role directories hold key files, not directories"
                              % os.path.join(keys_dir, full))
            if not name.endswith(".pem"):
                raise Refused("%s: a key file must end .pem" % os.path.join(keys_dir, full))
    out = []
    seen = {}
    for role in ROLES:
        d = os.path.join(keys_dir, role)
        names = sorted(os.listdir(d)) if os.path.isdir(d) else []
        files = [n for n in names if n.endswith(".pem")]
        if len(files) > 2:
            raise Refused("%s: a role holds at most two keys, the current and the next "
                          "(docs/signing.md §1)" % d)
        for n in files:
            fpath = os.path.join(d, n)
            der, key = load_pub(fpath)
            check_role(role, key, fpath)
            kid = hashlib.sha256(der).hexdigest()
            if kid in seen:
                raise Refused("%s: the same key is already listed in %s" % (fpath, seen[kid]))
            seen[kid] = fpath
            out.append((role, fpath, der))
    return out


def _hexlines(der, per=24):
    octets = ["0x%02x" % b for b in der]
    for lo in range(0, len(octets), per):
        yield "    " + ",".join(octets[lo:lo + per]) + ","


def generate(keys_dir, entries):
    """The whole C file as text, deterministic for the same (dir listing, keys)."""
    rel_dir = os.path.relpath(keys_dir, ROOT).replace(os.sep, "/")
    lines = []
    a = lines.append
    a("/* GENERATED by tools/make_trusted_keys.py from %s \u2014 do not edit */" % rel_dir)
    a("/* Write: make trusted-keys. Gate: make trusted-keys-check. The list of")
    a("   docs/signing.md §1, role order: release, app, fleet. */")
    a('#include "orb_trusted_keys.h"')
    a("")
    if not entries:
        a("/* An empty list is legal (this tree ships with one): the array holds one")
        a("   unused element so it still compiles, and orb_trusted_keys_n says 0. */")
        a("const orb_trusted_key_t orb_trusted_keys[1] = {")
        a("    { ORB_KEY_RELEASE, (const uint8_t *)0, 0, { 0 } }")
        a("};")
        a("const size_t orb_trusted_keys_n = 0;")
        a("")
        return "\n".join(lines)
    rows = []
    for i, (role, path, der) in enumerate(entries):
        sym = "der_%s_%d" % (role, i + 1)
        rows.append((role, sym, der, os.path.basename(path)))
        a("/* %s */" % os.path.basename(path))
        a("static const uint8_t %s[] = {" % sym)
        lines.extend(_hexlines(der))
        a("};")
        a("")
    a("const orb_trusted_key_t orb_trusted_keys[] = {")
    for role, sym, der, base in rows:
        kid = hashlib.sha256(der).digest()
        a("    /* %s */" % base)
        a("    { %s, %s, sizeof(%s)," % (ROLE_ENUM[role], sym, sym))
        a("      { %s } }," % ",".join("0x%02x" % b for b in kid))
    a("};")
    a("const size_t orb_trusted_keys_n = %d;" % len(rows))
    a("")
    return "\n".join(lines)
