#!/usr/bin/env python3
"""host_sig_test.py — K1 signature host suite.

Runs every firmware-image, .orbapp, release-sums and version case through
BOTH checkers — the C library (`main/sign/orb_sig.c` via `tools/host_sig_driver.c`
on mbedTLS) and the Python reference (`tools/orbsign.py`) — and asserts both
answer with the expected one-line verdict.

  python3 tools/host_sig_test.py                  run the suite
  python3 tools/host_sig_test.py --heap           per-check allocation accounting
  python3 tools/host_sig_test.py --soak N         every vector, N times, ASan+LSan
  python3 tools/host_sig_test.py --check-vectors  re-verify tests/fixtures/k1
  python3 tools/host_sig_test.py --cli OUT [--keys-dir DIR]   build only
  python3 tools/host_sig_test.py --gen-vectors    rewrite tests/fixtures/k1

mbedTLS is built once from $IDF_PATH/components/mbedtls/mbedtls (or
MBEDTLS_DIR) into ${TMPDIR:-/tmp}/orb-host-mbedtls-<sha256>/libmbedcrypto.a.
With neither set the suite FAILS naming the variable — it never skips silently.
"""
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIX = os.path.join(ROOT, "tests", "fixtures")
K1DIR = os.path.join(FIX, "k1")
KEYS = os.path.join(FIX, "keys")
TRUSTED = os.path.join(KEYS, "trusted")
AONLY = os.path.join(KEYS, "a-only")
PRIVATE = os.path.join(KEYS, "private")

sys.path.insert(0, HERE)
import orbsign  # noqa: E402  the reference implementation

CHECKS = [0]
FAILS = []


def check(name, ok, detail=""):
    CHECKS[0] += 1
    if not ok:
        FAILS.append("%s%s" % (name, (": " + detail) if detail else ""))


def expect_of(line):
    return line.split(":")[0].strip()


class Driver:
    """One compiled host_sig_driver, bound to one generated key list."""

    def __init__(self, exe, label):
        self.exe = exe
        self.label = label

    def run(self, *args):
        r = subprocess.run([self.exe] + list(args), capture_output=True, text=True,
                           timeout=60)
        return r.returncode, (r.stdout or "").strip()

    def verdict(self, *args):
        rc, out = self.run(*args)
        return out.splitlines()[0] if out else "io"

    def raw(self, *args):
        r = subprocess.run([self.exe] + list(args), capture_output=True, text=True,
                           timeout=120)
        return r.returncode, (r.stdout or ""), (r.stderr or "")


def mbedtls_source():
    d = os.environ.get("MBEDTLS_DIR")
    if not d:
        idf = os.environ.get("IDF_PATH")
        if not idf:
            sys.exit("host_sig_test: no mbedtls source: set IDF_PATH (or MBEDTLS_DIR)")
        d = os.path.join(idf, "components", "mbedtls", "mbedtls")
    if not os.path.isdir(os.path.join(d, "library")):
        sys.exit("host_sig_test: MBEDTLS_DIR=%s has no library/ (set IDF_PATH)" % d)
    return d


def mbedtls_lib():
    """Build (or reuse) libmbedcrypto.a; returns (libdir, includedir)."""
    src = mbedtls_source()
    hdr = os.path.join(src, "include", "mbedtls", "build_info.h")
    key = hashlib.sha256(open(hdr, "rb").read()).hexdigest()[:64]
    cache = os.path.join(os.environ.get("TMPDIR", "/tmp"), "orb-host-mbedtls-" + key)
    lib = os.path.join(cache, "libmbedcrypto.a")
    if not os.path.exists(lib):
        os.makedirs(cache, exist_ok=True)
        objs = []
        names = sorted(n for n in os.listdir(os.path.join(src, "library"))
                       if n.endswith(".c"))
        procs = []
        for n in names:
            o = os.path.join(cache, n[:-2] + ".o")
            if os.path.exists(o):
                objs.append(o)
                continue
            p = subprocess.Popen(
                ["gcc", "-O1", "-std=c99", "-w", "-c",
                 "-I", os.path.join(src, "include"),
                 os.path.join(src, "library", n), "-o", o],
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            procs.append((n, o, p))
        for n, o, p in procs:
            _, err = p.communicate()
            if p.returncode == 0:
                objs.append(o)
            elif b"error" in err:
                sys.exit("host_sig_test: mbedtls %s failed to build:\n%s" % (n, err.decode()[-800:]))
        objs.sort()
        subprocess.run(["ar", "rcs", lib] + objs, check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return cache, os.path.join(src, "include")


def gen_key_list(keys_dir, out_c):
    subprocess.run([sys.executable, os.path.join(HERE, "make_trusted_keys.py"),
                    "--keys-dir", keys_dir, "--out", out_c], check=True)


DRIVER_C = os.path.join(HERE, "host_sig_driver.c")
ORB_SIG_C = os.path.join(ROOT, "main", "sign", "orb_sig.c")
ORB_VER_C = os.path.join(ROOT, "main", "sign", "orb_version.c")
SAN = ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"]


def build_driver(keys_dir, out_exe, libdir, incdir, san=True, ldextra=()):
    tmp = tempfile.mkdtemp(prefix="orb-sig-")
    keys_c = os.path.join(tmp, "orb_trusted_keys_gen.c")
    gen_key_list(keys_dir, keys_c)
    base = ["-std=c99", "-Wall", "-Wextra", "-Werror", "-O1",
            "-I", os.path.join(ROOT, "main", "sign"), "-I", incdir,
            ORB_SIG_C, ORB_VER_C, keys_c, DRIVER_C,
            # the driver's accounting wrappers need their __real_ counterparts
            # linked in every build; they idle unless a heap verb opens a window
            "-Wl,--wrap=calloc", "-Wl,--wrap=free"]
    if san:
        cmd = ["gcc"] + base + SAN + list(ldextra) + ["-L", libdir, "-lmbedcrypto", "-lm", "-o", out_exe]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            sys.exit("host_sig_test: driver build failed:\n" + r.stderr[-2000:])
        if os.path.exists(out_exe):
            p = subprocess.run([out_exe, "--noop"], capture_output=True)
            if p.returncode != 0:
                os.unlink(out_exe)
            else:
                return tmp
        # sanitizer runtime cannot start here: rebuild without sanitizers
        if not getattr(build_driver, "noted", False):
            print("NOTE: sanitizers unavailable in this environment; rebuilt the driver without them")
            build_driver.noted = True
        ldextra = ()
    cmd = ["gcc"] + base + list(ldextra) + ["-L", libdir, "-lmbedcrypto", "-lm", "-o", out_exe]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit("host_sig_test: driver build (no sanitizers) failed:\n" + r.stderr[-2000:])
    return tmp


# ---- synthetic images (the suite's own builder, docs/signing.md §2) ----------

def build_image(payloads, hash_appended=0, magic=0xE9, seg_count=None, checksum=True):
    nseg = len(payloads) if seg_count is None else seg_count
    h = bytearray(24)
    h[0] = magic
    h[1] = nseg
    h[2] = 2
    h[3] = 0x20
    h[4] = 0x07
    h[5:9] = struct.pack("<I", 0x403C0020)
    h[9:13] = struct.pack("<I", 0x3FCE0000)
    h[23] = hash_appended
    out = bytearray(bytes(h))
    off = 0x3C000020
    for p in payloads:
        out += struct.pack("<II", off, len(p))
        out += p
        off += len(p)
    if hash_appended:
        out += b"\xaa" * 32
    if checksum:
        out.append(0xB3)
        out += b"\xff" * ((-len(out)) % 16)
    return bytes(out)


def pad_image(data):
    return data + b"\xff" * ((orbsign.align4096(len(data)) - len(data)) % 4096)


def sign_image_bytes(data, key_names, keys_dir=None, workdir=None):
    """orbsign the unsigned bytes; returns the signed file bytes."""
    src = os.path.join(workdir, "in.bin")
    dst = os.path.join(workdir, "out.bin")
    with open(src, "wb") as f:
        f.write(data)
    argv = ["sign-image"]
    for k in key_names:
        argv += ["--key", os.path.join(PRIVATE, k)]
    argv += [src, dst]
    code, _ = orbsign.orb_cmd(argv[0], argv[1:])
    assert code == 0
    out = open(dst, "rb").read()
    os.unlink(src)
    os.unlink(dst)
    return out


def flip(data, off, bits=0x01):
    b = bytearray(data)
    b[off] ^= bits
    return bytes(b)


def refix_block_crc(data, blk_off):
    """Recompute an SBv2 block's own CRC32 (over its first 1196 bytes, at +1196)
    after surgery, so the case tests signature math and not the checksum."""
    b = bytearray(data)
    struct.pack_into("<I", b, blk_off + 1196,
                     orbsign.zlib.crc32(bytes(b[blk_off:blk_off + 1196])) & 0xFFFFFFFF)
    return bytes(b)


def py_line(sub, argv):
    """Run one orbsign verify through the CLI; return (code, first line)."""
    r = subprocess.run([sys.executable, os.path.join(HERE, "orbsign.py"), sub] + argv,
                       capture_output=True, text=True, cwd=ROOT, timeout=60)
    out = (r.stdout + r.stderr).strip().splitlines()
    return r.returncode, out[0] if out else ""


def claim_line(path, kd, slug, version):
    """docs/signing.md §3's app check with the installer's claimed identity, run
    in-process: the CLI takes no claim, the C driver does — this is its py twin."""
    try:
        v = orbsign.verify_app(open(path, "rb").read(), orbsign.load_role_keys(kd),
                               slug, version)
    except orbsign.Verdict as e:
        v = e
    return orbsign.fmt_verdict(v)


def check_pair(driver, name, c_args, py_sub, py_argv, expect, py_only=False, c_only=False):
    """Assert BOTH checkers answer with `expect` (word, or exact ok-line)."""
    if py_only:
        line = py_line(py_sub, py_argv)[1]
    elif c_only:
        line = driver.verdict(*c_args)
    else:
        line = driver.verdict(*c_args)
    def matches(ln):
        return (ln == expect or ln.startswith(expect + " ")) if expect.startswith("ok") \
            else expect_of(ln) == expect
    if not c_only:
        pline = py_line(py_sub, py_argv)[1]
        check("py " + name, matches(pline), "got %r want %r" % (pline, expect))
    if not py_only:
        cline = line
        check("c  " + name, matches(cline), "got %r want %r" % (cline, expect))


# ---- app trailer surgery ------------------------------------------------------

def parse_header_app(path):
    import orbapp
    hdr = orbapp.parse_header(open(path, "rb").read())
    return hdr["slug"], hdr["version"]


def app_sign_bytes(data, key_names, keys_dir=None, workdir=None, paid=False):
    src = os.path.join(workdir, "in.orbapp")
    dst = os.path.join(workdir, "out.orbapp")
    with open(src, "wb") as f:
        f.write(data)
    argv = ["sign-app"] + (["--paid"] if paid else [])
    for k in key_names:
        argv += ["--key", os.path.join(PRIVATE, k)]
    argv += [src, dst]
    code, _ = orbsign.orb_cmd(argv[0], argv[1:])
    assert code == 0
    out = open(dst, "rb").read()
    os.unlink(src)
    os.unlink(dst)
    return out


def kid_of(name):
    key = orbsign.load_private(os.path.join(PRIVATE, name))
    return orbsign.key_id_of_der(orbsign.spki_der(key)).hex()


def rebuild_app_trailer(data, mutate):
    """Parse data's trailer, hand the record list to `mutate`, re-append."""
    body_len, recs = orbsign.parse_app_trailer(data)
    recs = mutate([list(r) for r in recs])
    return data[:body_len] + orbsign.build_trailer([tuple(r) for r in recs]) if recs \
        else data[:body_len]


def app_case(name, drivers, workdir, data, slug, version, expect,
             keys_dir=TRUSTED, aonly=False, claim=False):
    path = os.path.join(workdir, name + ".orbapp")
    with open(path, "wb") as f:
        f.write(data)
    drv = drivers["a-only" if aonly else "trusted"]
    kd = AONLY if aonly else keys_dir
    if claim:  # the claim differs from the header: only the driver sees a claim
        line = drv.verdict("app", path, slug, version)
        ok = (line == expect or line.startswith(expect + " ")) if expect.startswith("ok") \
            else expect_of(line) == expect
        check("c  app " + name, ok, "got %r want %r" % (line, expect))
        pline = claim_line(path, kd, slug, version)
        ok = (pline == expect or pline.startswith(expect + " ")) if expect.startswith("ok") \
            else expect_of(pline) == expect
        check("py app " + name, ok, "got %r want %r" % (pline, expect))
    else:
        check_pair(drv, "app " + name, ("app", path, slug, version),
                   "verify-app", ["--keys-dir", kd, path], expect)
    os.unlink(path)


def fw_case(name, drivers, workdir, data, expect, aonly=False):
    path = os.path.join(workdir, name + ".bin")
    with open(path, "wb") as f:
        f.write(data)
    check_pair(drivers["a-only" if aonly else "trusted"], "fw " + name,
               ("fw", path), "verify-image",
               ["--keys-dir", AONLY if aonly else TRUSTED, path], expect)
    os.unlink(path)


def firmware_cases(drivers, workdir):
    base = build_image([b"A" * 1024, b"B" * 512])
    RA = "TEST-ONLY-release-a.pem"
    RB = "TEST-ONLY-release-b.pem"
    RU = "TEST-ONLY-untrusted-release.pem"
    sra = sign_image_bytes(base, [RA], workdir=workdir)
    srb = sign_image_bytes(base, [RB], workdir=workdir)
    sru = sign_image_bytes(base, [RU], workdir=workdir)
    both = sign_image_bytes(base, [RU, RA], workdir=workdir)
    two_bad = sign_image_bytes(base, [RA, RB], workdir=workdir)
    two_bad = flip(two_bad, 4096 + 1216 + 900)  # corrupt the second block's signature
    two_bad = refix_block_crc(two_bad, 4096 + 1216)  # so only the sig fails, not the CRC
    hashed = build_image([b"C" * 300], hash_appended=1)
    sh = sign_image_bytes(hashed, [RA], workdir=workdir)
    fw_case("ok-a", drivers, workdir, sra, "ok release")
    fw_case("ok-b", drivers, workdir, srb, "ok release")
    fw_case("b-aonly", drivers, workdir, srb, "untrusted", aonly=True)
    fw_case("untrusted", drivers, workdir, sru, "untrusted")
    fw_case("unsigned-bare", drivers, workdir, base, "unsigned")
    fw_case("unsigned-pad", drivers, workdir, pad_image(base), "unsigned")
    fw_case("sector-ff", drivers, workdir, pad_image(base) + b"\xff" * 4096, "unsigned")
    fw_case("flip-payload", drivers, workdir, flip(sra, 100), "tampered")
    fw_case("flip-sig", drivers, workdir, refix_block_crc(flip(sra, 4096 + 812), 4096),
            "tampered")
    fw_case("flip-crc", drivers, workdir, flip(sra, 4096 + 1196), "damaged")
    fw_case("flip-digest", drivers, workdir, flip(sra, 4096 + 4), "damaged")
    fw_case("short-1", drivers, workdir, sra[:-1], "malformed")
    fw_case("long-1", drivers, workdir, sra + b"\x00", "malformed")
    other = build_image([b"D" * 1024, b"E" * 512])
    sother = sign_image_bytes(other, [RA], workdir=workdir)
    swap = bytearray(sra)
    swap[4096:] = sother[4096:]
    fw_case("sector-swapped", drivers, workdir, bytes(swap), "tampered")
    fw_case("untrusted-then-a", drivers, workdir, both, "ok release")
    fw_case("a-good-b-corrupt", drivers, workdir, two_bad, "tampered")
    e3 = bytearray(sra)
    e3[4096 + 420:4096 + 424] = struct.pack("<I", 3)
    e3[4096 + 1196:4096 + 1200] = struct.pack("<I", orbsign.zlib.crc32(bytes(e3[4096:4096 + 1196])) & 0xFFFFFFFF)
    fw_case("e-is-3", drivers, workdir, bytes(e3), "untrusted")
    seg_over = bytearray(base)
    seg_over[24 + 4:24 + 8] = struct.pack("<I", 10 ** 6)  # first segment dlen past EOF
    fw_case("seg-past-eof", drivers, workdir, pad_image(bytes(seg_over)) + b"\xff" * 4096, "malformed")
    seg_of = bytearray(base)
    seg_of[24 + 4:24 + 8] = struct.pack("<I", 0xFFFFFFFF)  # overflow guard
    fw_case("seg-overflow", drivers, workdir, pad_image(bytes(seg_of)) + b"\xff" * 4096, "malformed")
    no_seg = bytearray(base)
    no_seg[1] = 0
    fw_case("no-segments", drivers, workdir, pad_image(bytes(no_seg)) + b"\xff" * 4096, "malformed")
    fw_case("empty-file", drivers, workdir, b"", "malformed")
    fw_case("appended-hash", drivers, workdir, sh, "ok release")
    real = os.path.join(ROOT, "build", "gorb-os.bin")
    if os.path.exists(real):
        fw_case("real-unsigned", drivers, workdir, open(real, "rb").read(), "unsigned")


def app_cases(drivers, workdir):
    plain = open(os.path.join(FIX, "plain.orbapp"), "rb").read()
    slug, version = parse_header_app(os.path.join(FIX, "plain.orbapp"))
    AA = "TEST-ONLY-app-a.pem"
    AB = "TEST-ONLY-app-b.pem"
    AU = "TEST-ONLY-untrusted-app.pem"
    sa = app_sign_bytes(plain, [AA], workdir=workdir)
    sb = app_sign_bytes(plain, [AB], workdir=workdir)
    sr = app_sign_bytes(plain, ["TEST-ONLY-release-a.pem"], workdir=workdir)
    su = app_sign_bytes(plain, [AU], workdir=workdir)
    app_case("unsigned", drivers, workdir, plain, slug, version, "unsigned")
    app_case("app-a", drivers, workdir, sa, slug, version, "ok app")
    app_case("app-b", drivers, workdir, sb, slug, version, "ok app")
    app_case("release-a", drivers, workdir, sr, slug, version, "ok release")
    app_case("untrusted-app", drivers, workdir, su, slug, version, "unsigned")
    app_case("body-flipped", drivers, workdir, flip(sa, 300), slug, version, "tampered")
    app_case("other-slug", drivers, workdir, sa, slug + "x", version, "tampered", claim=True)
    app_case("other-version", drivers, workdir, sa, slug, version + "9", "tampered",
             claim=True)
    app_case("b-aonly", drivers, workdir, sb, slug, version, "unsigned", aonly=True)
    crc_bad = bytearray(sa)
    crc_bad[-12] ^= 0xFF          # the trailer footer's crc32 field, bytes -16..-12
    app_case("crc-wrong", drivers, workdir, bytes(crc_bad), slug, version, "damaged")
    sl63 = rebuild_app_trailer(sa, lambda r: [[r[0][0], r[0][1], 63, r[0][3], r[0][4]]])
    app_case("siglen-63", drivers, workdir, sl63, slug, version, "damaged")
    body_len = orbsign.parse_app_trailer(sa)[0]
    cnt0 = bytearray(sa)
    cnt0[body_len] = 0
    app_case("count-0", drivers, workdir, bytes(cnt0), slug, version, "damaged")
    blong = bytearray(sa)
    struct.pack_into("<I", blong, len(blong) - 16, 99999)
    app_case("blocklen-past", drivers, workdir, bytes(blong), slug, version, "damaged")
    gap = sa[:len(sa) - 16] + b"\x00" + sa[len(sa) - 16:]
    app_case("gap-byte", drivers, workdir, gap, slug, version, "damaged")
    two_u_ok = app_sign_bytes(plain, [AU], workdir=workdir)
    two_u_ok = rebuild_app_trailer(two_u_ok, lambda r: r + list(orbsign.parse_app_trailer(sa)[1]))
    app_case("two-untrusted-app-a", drivers, workdir, two_u_ok, slug, version, "ok app")
    # docs/signing.md §3: count is 1 to 4, so four release records — the largest trailer,
    # 4 + 4*420 + 16 = 1700 bytes — is a legal one, and the trusted last record wins.
    RU = "TEST-ONLY-untrusted-release.pem"
    four_rel = app_sign_bytes(plain, [RU, RU, RU, "TEST-ONLY-release-a.pem"], workdir=workdir)
    check("four-release trailer is 1700 bytes",
          struct.unpack_from("<I", four_rel, len(four_rel) - 16)[0] == 1700)
    app_case("four-release-records", drivers, workdir, four_rel, slug, version, "ok release")
    five = rebuild_app_trailer(four_rel, lambda r: r + [r[0]])
    app_case("five-records", drivers, workdir, five, slug, version, "damaged")
    both_mix = app_sign_bytes(plain, [AA], workdir=workdir)
    bad_b = [list(x) for x in orbsign.parse_app_trailer(sb)[1]]
    bad_b[0][4] = bytes(b ^ 0xFF for b in bad_b[0][4][:16]) + bad_b[0][4][16:]
    mix = rebuild_app_trailer(both_mix, lambda r: r + bad_b)
    app_case("a-good-b-bad", drivers, workdir, mix, slug, version, "tampered")
    rs0 = rebuild_app_trailer(sa, lambda r: [[r[0][0], r[0][1], r[0][2], r[0][3], b"\x00" * 64]])
    app_case("ecdsa-r0", drivers, workdir, rs0, slug, version, "tampered")
    sn = int("0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2F", 16)
    rsN = rebuild_app_trailer(sa, lambda r: [[r[0][0], r[0][1], r[0][2], r[0][3],
                                             r[0][4][:32] + sn.to_bytes(32, "big")]])
    app_case("ecdsa-s-n", drivers, workdir, rsN, slug, version, "tampered")
    trunc = sa[:-1]
    app_case("truncated", drivers, workdir, trunc, slug, version, "unsigned")
    role_app_id = rebuild_app_trailer(sa, lambda r: [[1, r[0][1], r[0][2], r[0][3], r[0][4]]])
    app_case("role-release-app-id", drivers, workdir, role_app_id, slug, version, "damaged")
    fleet = rebuild_app_trailer(sa, lambda r: [[3, r[0][1], r[0][2], r[0][3], r[0][4]]])
    app_case("role-fleet-record", drivers, workdir, fleet, slug, version, "damaged")
    rs0s = rebuild_app_trailer(sa, lambda r: [[r[0][0], r[0][1], r[0][2], r[0][3],
                                               r[0][4][32:] and b"\x00" * 64]])
    app_case("ecdsa-s0", drivers, workdir, rs0s, slug, version, "tampered")


def paid_cases(drivers, workdir):
    """M1f (docs/signing.md §3): the paid message. Both checkers say `paid` exactly when a
    trusted app record signs it, never for a free one, and a pre-M1f checker (the v1
    message only) finds the paid record tampered."""
    plain = open(os.path.join(FIX, "plain.orbapp"), "rb").read()
    slug, version = parse_header_app(os.path.join(FIX, "plain.orbapp"))
    AA, AB = "TEST-ONLY-app-a.pem", "TEST-ONLY-app-b.pem"
    ka, kb = kid_of(AA), kid_of(AB)
    pa = app_sign_bytes(plain, [AA], workdir=workdir, paid=True)
    fa = app_sign_bytes(plain, [AA], workdir=workdir)
    app_case("paid-a", drivers, workdir, pa, slug, version, "ok app %s paid" % ka)
    exact = lambda line: line == "ok app %s" % ka      # noqa: E731
    path = os.path.join(workdir, "free.orbapp")
    with open(path, "wb") as f:
        f.write(fa)
    check("c  free app carries no paid mark", exact(drivers["trusted"].verdict("app", path, slug, version)))
    check("py free app carries no paid mark",
          exact(py_line("verify-app", ["--keys-dir", TRUSTED, path])[1]))
    os.unlink(path)
    app_case("paid-body-flipped", drivers, workdir, flip(pa, 300), slug, version, "tampered")
    app_case("paid-b-aonly", drivers, workdir,
             app_sign_bytes(plain, [AB], workdir=workdir, paid=True), slug, version,
             "unsigned", aonly=True)
    app_case("paid-other-slug", drivers, workdir, pa, slug + "x", version, "tampered", claim=True)
    # a paid record beside a free one from another trusted key: paid (the stricter answer)
    pb = app_sign_bytes(plain, [AB], workdir=workdir, paid=True)
    mixed = rebuild_app_trailer(fa, lambda r: r + [list(x) for x in orbsign.parse_app_trailer(pb)[1]])
    app_case("free-a-paid-b", drivers, workdir, mixed, slug, version, "ok app %s paid" % ka)
    del kb
    # H14: what a pre-M1f orb computes (the v1 message only) does not verify the paid record
    body_len, recs = orbsign.parse_app_trailer(pa)
    pub = [k for r, der, k in orbsign.load_role_keys(TRUSTED) if orbsign.key_id_of_der(der) == recs[0][3]][0]
    check("pre-M1f: the paid record fails the v1 message",
          not orbsign.verify_message(pub, orbsign.app_message(slug, version, pa[:body_len]), recs[0][4]))
    check("the paid record passes the paid message",
          orbsign.verify_message(pub, orbsign.app_message(slug, version, pa[:body_len], paid=True), recs[0][4]))
    try:
        app_sign_bytes(plain, ["TEST-ONLY-release-a.pem"], workdir=workdir, paid=True)
        check("sign-app --paid refuses a release key", False)
    except (orbsign.Fail, AssertionError):
        check("sign-app --paid refuses a release key", True)


# ---- release sums (docs/signing.md §4) — Python side only --------------------

def short_rs_cases(drivers, workdir):
    """A P-256 signature whose r or s has a zero top byte (about 1 in 128) is as valid as any
    other; both checkers must take it. Sign until one turns up, put it in the trailer, check."""
    plain = open(os.path.join(FIX, "plain.orbapp"), "rb").read()
    slug, version = parse_header_app(os.path.join(FIX, "plain.orbapp"))
    key = orbsign.load_private(os.path.join(PRIVATE, "TEST-ONLY-app-a.pem"))
    msg = orbsign.app_message(slug, version, plain)
    short = None
    for _ in range(5000):
        sig = orbsign.sign_message(key, msg)
        if sig[0] == 0 or sig[32] == 0:
            short = sig
            break
    check("short r/s: found a signature with a zero top byte", short is not None)
    if short is None:
        return
    signed = app_sign_bytes(plain, ["TEST-ONLY-app-a.pem"], workdir=workdir)
    data = rebuild_app_trailer(signed, lambda r: [[r[0][0], r[0][1], r[0][2], r[0][3], short]])
    app_case("short-r-or-s", drivers, workdir, data, slug, version, "ok app")


def sums_cases(workdir):
    import base64
    import re as _re
    sums = ("a" * 64 + "  file.bin\n").encode()
    tag = "v9.9.9-k1test"
    spath = os.path.join(workdir, "sha256sums.txt")
    sigpath = os.path.join(workdir, "sha256sums.txt.sig")

    def sign(tag_, key="TEST-ONLY-release-a.pem"):
        with open(spath, "wb") as f:
            f.write(sums)
        orbsign.orb_cmd("sign-sums", ["--key", os.path.join(PRIVATE, key),
                                      "--tag", tag_, spath, sigpath])
        return open(sigpath, "rb").read()

    def verify(sig_bytes, tag_=tag, data=None):
        argv = ["--keys-dir", TRUSTED, "--tag", tag_, spath, sigpath]
        with open(spath, "wb") as f:
            f.write(data or sums)
        with open(sigpath, "wb") as f:
            f.write(sig_bytes)
        code, line = py_line("verify-sums", argv)
        return code, line

    good = sign(tag)
    code, line = verify(good)
    check("sums good", line.startswith("ok release"), line)
    code, line = verify(good, tag_="v9.9.8")
    check("sums other tag", line.startswith("tampered"), line)
    code, line = verify(sign(tag, "TEST-ONLY-untrusted-release.pem"))
    check("sums other key", line.startswith("untrusted"), line)
    obj = json.loads(good)
    obj2 = dict(obj)
    obj2["extra"] = 1
    code, line = verify(json.dumps(obj2, separators=(",", ":")).encode() + b"\n")
    check("sums extra key", line.startswith("malformed"), line)
    obj3 = {k: obj[k] for k in ("format", "alg", "key")}
    code, line = verify(json.dumps(obj3, separators=(",", ":")).encode() + b"\n")
    check("sums missing sig key", line.startswith("malformed"), line)
    raw = base64.b64decode(obj["sig"])
    short = dict(obj)
    short["sig"] = base64.b64encode(raw[:383]).decode()
    code, line = verify(json.dumps(short, separators=(",", ":")).encode() + b"\n")
    check("sums sig 383", line.startswith("malformed"), line)
    long = dict(obj)
    long["sig"] = base64.b64encode(raw + b"\x00").decode()
    code, line = verify(json.dumps(long, separators=(",", ":")).encode() + b"\n")
    check("sums sig 385", line.startswith("malformed"), line)
    nopad = dict(obj)
    nopad["sig"] = base64.b64encode(raw[:383]).decode().rstrip("=")  # 383 B needs '='; stripped
    code, line = verify(json.dumps(nopad, separators=(",", ":")).encode() + b"\n")
    check("sums b64 no padding", line.startswith("malformed"), line)
    nl = dict(obj)
    s64 = nl["sig"]
    nl["sig"] = s64[:40] + "\n" + s64[40:]
    code, line = verify(json.dumps(nl, separators=(",", ":")).encode() + b"\n")
    check("sums b64 newline", line.startswith("malformed"), line)
    up = dict(obj)
    up["key"] = up["key"].upper()
    code, line = verify(json.dumps(up, separators=(",", ":")).encode() + b"\n")
    check("sums upper hex", line.startswith("malformed"), line)
    code, line = verify(good + b"\x20" * (4096 - len(good) + 1))
    check("sums 4097 bytes", line.startswith("malformed"), line)
    code, line = verify(b"not json at all\n")
    check("sums not json", line.startswith("malformed"), line)
    code, line = verify(b"[] \n")
    check("sums json array", line.startswith("malformed"), line)
    os.path.exists(spath) and os.unlink(spath)
    os.path.exists(sigpath) and os.unlink(sigpath)


# ---- the one version order ---------------------------------------------------

VERSION_CASES = [
    ("v1.2.3", "v1.2.4", "newer"), ("v1.2.3", "v1.2.3", "identical"),
    ("", "", "ask"), ("v1.2.3", "", "ask"),
    ("v1.2.3+a", "v1.2.3+b", "ask"),
    ("v1.3.0-rc.1", "v1.3.0", "newer"), ("v1.3.0", "v1.3.0-rc.1", "ask"),
    ("v1.0.0-rc.1", "v1.0.0-rc.2", "newer"), ("v1.0.0-rc.2", "v1.0.0-rc.10", "newer"),
    ("v1.0.0-1", "v1.0.0-a", "newer"),
    ("v1.0.0-alpha", "v1.0.0-alpha.1", "newer"),
    ("v1.0.0-alpha.1", "v1.0.0-alpha.beta", "newer"),
    ("v1.0.0-beta", "v1.0.0-beta.2", "newer"), ("v1.0.0-beta.2", "v1.0.0-beta.11", "newer"),
    ("v1.0.0-alpha.1", "v1.0.0-alpha", "ask"),
    ("v1.0.0-beta.11", "v1.0.0-beta.2", "ask"), ("v1.0.0-alpha.beta", "v1.0.0-alpha.1", "ask"),
    ("v1.0.0-rc.1", "v1.0.0", "newer"), ("v1.0.0", "v1.0.0-rc.1", "ask"),
    ("1.2.3", "v1.2.3", "ask"), ("v01.2.3", "v1.2.3", "ask"),
    ("v" + "1" * 31, "v2.0.0", "ask"),
    ("v1.9.0", "v1.10.0", "newer"), ("v2.0.0", "v1.99.99", "ask"),
    ("v1.2.3-dirty", "v1.2.3-dirty.1", "newer"),
    ("v1.2.3+abc-dirty", "v1.2.4", "newer"),
    ("v1.2.3-dirty", "v1.2.3", "newer"), ("v1.2.3", "v1.2.3-dirty", "ask"),
]


def version_cases(drivers):
    d = drivers["trusted"]
    for installed, incoming, expect in VERSION_CASES:
        line = d.verdict("ver", installed, incoming)
        got = line.split()[0] if line else "?"
        check("c  ver %s->%s" % (installed, incoming), got == expect,
              "got %r want %r" % (line, expect))
        p = orbsign.ver_order(installed, incoming)
        check("py ver %s->%s" % (installed, incoming), p == expect,
              "got %r want %r" % (p, expect))


# ---- make_trusted_keys.py ------------------------------------------------------

def keylist_cases(workdir):
    mkt = os.path.join(HERE, "make_trusted_keys.py")

    def run(args):
        r = subprocess.run([sys.executable, mkt] + args, capture_output=True, text=True)
        return r.returncode, (r.stdout + r.stderr).strip().splitlines()

    def dir_with(names, src_dir=PRIVATE, pub=True):
        d = os.path.join(workdir, names)
        os.makedirs(os.path.join(d, "release"), exist_ok=True)
        os.makedirs(os.path.join(d, "app"), exist_ok=True)
        os.makedirs(os.path.join(d, "fleet"), exist_ok=True)
        return d
    from cryptography.hazmat.primitives.asymmetric import rsa as _rsa
    from cryptography.hazmat.primitives.asymmetric import ec as _ec
    from cryptography.hazmat.primitives import serialization as _ser
    r2048 = _rsa.generate_private_key(65537, 2048)
    r3072 = _rsa.generate_private_key(65537, 3072)
    p256 = _ec.generate_private_key(_ec.SECP256R1())
    def pub_pem(k):
        return k.public_key().public_bytes(_ser.Encoding.PEM,
                                           _ser.PublicFormat.SubjectPublicKeyInfo)
    two = [open(os.path.join(TRUSTED, "release", n), "rb").read()
           for n in ("TEST-ONLY-release-a.pem", "TEST-ONLY-release-b.pem")]
    pems = {
        "rsa2048.pem": pub_pem(r2048),
        "rsa3072.pem": pub_pem(r3072),
        "p256.pem": pub_pem(p256),
        "priv.pem": open(os.path.join(PRIVATE, "TEST-ONLY-release-a.pem"), "rb").read(),
        "garbage.pem": b"not a key\n",
        "twopems.pem": two[0] + two[1],
    }
    def mk(name, role, files):
        d = os.path.join(workdir, name)
        for sub in ("release", "app", "fleet"):
            os.makedirs(os.path.join(d, sub), exist_ok=True)
        for fn, (sub, src) in files.items():
            data = pems.get(src) or open(os.path.join(PRIVATE, src), "rb").read()
            open(os.path.join(d, sub, fn), "wb").write(data)
        return d
    bad_dirs = {
        "three release keys": mk("k3rel", "release", {
            "a.pem": ("release", "TEST-ONLY-release-a.pem"),
            "b.pem": ("release", "TEST-ONLY-release-b.pem"),
            "c.pem": ("release", "TEST-ONLY-untrusted-release.pem")}),
        "rsa2048 in release": mk("k2048", "release", {"x.pem": ("release", "rsa2048.pem")}),
        "p256 in release": mk("kp256", "release", {"x.pem": ("release", "p256.pem")}),
        "rsa3072 in app": mk("krapp", "app", {"x.pem": ("app", "rsa3072.pem")}),
        "a private key": mk("kpriv", "release", {"x.pem": ("release", "priv.pem")}),
        "same key twice": mk("ktwice", "release", {
            "a.pem": ("release", "TEST-ONLY-app-a.pem"),
            "b.pem": ("app", "TEST-ONLY-app-a.pem")}),
        "two pems one file": mk("ktwo", "release", {"x.pem": ("release", "twopems.pem")}),
        "garbage": mk("kgarbage", "release", {"x.pem": ("release", "garbage.pem")}),
    }
    for why, d in bad_dirs.items():
        code, out = run(["--keys-dir", d, "--out", os.path.join(workdir, "k.c")])
        check("keys refuse: " + why, code == 1, " ".join(out)[:120])
    stray = os.path.join(workdir, "kstray", "foo")
    os.makedirs(stray, exist_ok=True)
    shutil.copy(os.path.join(TRUSTED, "release", "TEST-ONLY-release-a.pem"),
                os.path.join(stray, "x.pem"))
    os.makedirs(os.path.join(workdir, "kstray", "release"), exist_ok=True)
    os.makedirs(os.path.join(workdir, "kstray", "app"), exist_ok=True)
    os.makedirs(os.path.join(workdir, "kstray", "fleet"), exist_ok=True)
    code, out = run(["--keys-dir", os.path.join(workdir, "kstray"),
                     "--out", os.path.join(workdir, "k.c")])
    check("keys refuse: stray dir", code == 1, " ".join(out)[:120])
    out_c = os.path.join(workdir, "good.c")
    code, out = run(["--keys-dir", TRUSTED, "--out", out_c])
    check("keys accept: fixtures", code == 0, " ".join(out)[:120])
    code, out = run(["--check", "--keys-dir", TRUSTED, "--out", out_c])
    check("keys --check holds", code == 0, " ".join(out)[:120])
    with open(out_c, "ab") as f:
        f.write(b"/* hand edited */\n")
    code, out = run(["--check", "--keys-dir", TRUSTED, "--out", out_c])
    check("keys --check catches edits", code == 1, " ".join(out)[:120])
    fresh = os.path.join(workdir, "fresh")
    os.makedirs(os.path.join(fresh, "release"), exist_ok=True)
    os.makedirs(os.path.join(fresh, "app"), exist_ok=True)
    os.makedirs(os.path.join(fresh, "fleet"), exist_ok=True)
    big = _rsa.generate_private_key(65537, 3072)
    pub = big.public_key().public_bytes(_ser.Encoding.PEM,
                                        _ser.PublicFormat.SubjectPublicKeyInfo)
    open(os.path.join(fresh, "release", "REAL-not-test.pem"), "wb").write(pub)
    code, out = run(["--release-check", "--keys-dir", fresh])
    check("release-check passes real keys", code == 0, " ".join(out)[:120])
    shutil.rmtree(fresh)
    # an empty release role, in a tree of its own: the repository's keys/ holds the real
    # release key since v1.9.0, so it is not the empty case any more
    empty = os.path.join(workdir, "empty")
    for role in ("release", "app", "fleet"):
        os.makedirs(os.path.join(empty, role), exist_ok=True)
    code, out = run(["--release-check", "--keys-dir", empty])
    check("release-check fails on an empty release role", code == 1, " ".join(out)[:120])
    shutil.rmtree(empty)
    # and the repository's own keys/ answers by what it holds: a release key, or a refusal
    has_rel = any(n.endswith(".pem") for n in os.listdir(os.path.join(ROOT, "keys", "release")))
    code, out = run(["--release-check"])
    check("release-check on keys/ %s" % ("passes (it holds a release key)" if has_rel else "fails (no release key)"),
          code == (0 if has_rel else 1), " ".join(out)[:120])
    code, out = run(["--release-check", "--keys-dir", TRUSTED])
    check("release-check fails on test keys", code == 1, " ".join(out)[:120])


# ---- espsecure byte compatibility (both directions) ---------------------------

def espsecure_python():
    idf = os.environ.get("IDF_PATH")
    cands = []
    envp = os.environ.get("IDF_PYTHON_ENV_PATH")   # export.sh sets it (the espressif/idf image keeps its env elsewhere)
    if envp:
        cands.append(os.path.join(envp, "bin", "python3"))
    if idf:
        root = os.path.join(os.path.dirname(idf.rstrip("/")), "tools", "python_env")
        if os.path.isdir(root):
            cands += [os.path.join(root, d, "bin", "python3") for d in sorted(os.listdir(root))]
    for c in cands:
        if os.path.exists(c) and subprocess.run(
                [c, "-c", "import espsecure"], capture_output=True).returncode == 0:
            return c
    if subprocess.run([sys.executable, "-c", "import espsecure"],
                      capture_output=True).returncode == 0:
        return sys.executable
    return None


def espsecure_cases(drivers, workdir):
    py = espsecure_python()
    if py is None:
        print("SKIP: espsecure not importable (no IDF python env); byte-compat not checked")
        return
    base = build_image([b"A" * 1024, b"B" * 512])
    signed = sign_image_bytes(base, ["TEST-ONLY-release-a.pem"], workdir=workdir)
    f1 = os.path.join(workdir, "orbsign-signed.bin")
    with open(f1, "wb") as f:
        f.write(signed)
    r = subprocess.run([py, "-m", "espsecure", "verify_signature", "--version", "2",
                        "--keyfile", os.path.join(TRUSTED, "release", "TEST-ONLY-release-a.pem"),
                        f1], capture_output=True, text=True)
    check("espsecure verifies our sign-image", r.returncode == 0,
          (r.stdout + r.stderr).strip()[-160:])
    src = os.path.join(workdir, "pad.bin")
    with open(src, "wb") as f:
        f.write(pad_image(base))
    out = os.path.join(workdir, "espsecure-signed.bin")
    r = subprocess.run([py, "-m", "espsecure", "sign_data", "--version", "2",
                        "--keyfile", os.path.join(PRIVATE, "TEST-ONLY-release-a.pem"),
                        "--output", out, src], capture_output=True, text=True)
    check("espsecure sign_data runs", r.returncode == 0, (r.stdout + r.stderr)[-160:])
    if r.returncode == 0:
        check_pair(drivers["trusted"], "fw espsecure-signed", ("fw", out),
                   "verify-image", ["--keys-dir", TRUSTED, out], "ok release")


# ---- vectors -----------------------------------------------------------------

def vector_cases(workdir):
    """(name, kind, file bytes, sig bytes, slug, version, tag, keys, expect)"""
    plain = open(os.path.join(FIX, "plain.orbapp"), "rb").read()
    slug, version = parse_header_app(os.path.join(FIX, "plain.orbapp"))
    out = []
    app_cases_v = []
    def add(name, kind, file_bytes, expect, sig=None, s=None, v=None,
            tag=None, keys="trusted", claim=False):
        out.append({"name": name, "kind": kind,
                    **({"file": file_bytes} if file_bytes is not None else {}),
                    "expect": expect,
                    **({"sig": sig} if sig is not None else {}),
                    **({"slug": s} if s is not None else {}),
                    **({"version": v} if v is not None else {}),
                    **({"tag": tag} if tag is not None else {}),
                    **({"claim": True} if claim else {}),
                    "keys": keys})
    add("app-unsigned", "app", plain, "unsigned", s=slug, v=version)
    sa = app_sign_bytes(plain, ["TEST-ONLY-app-a.pem"], workdir=workdir)
    sb = app_sign_bytes(plain, ["TEST-ONLY-app-b.pem"], workdir=workdir)
    sr = app_sign_bytes(plain, ["TEST-ONLY-release-a.pem"], workdir=workdir)
    su = app_sign_bytes(plain, ["TEST-ONLY-untrusted-app.pem"], workdir=workdir)
    add("app-a", "app", sa, "ok app", s=slug, v=version)
    add("app-b", "app", sb, "ok app", s=slug, v=version)
    add("app-release", "app", sr, "ok release", s=slug, v=version)
    add("app-untrusted", "app", su, "unsigned", s=slug, v=version)
    add("app-body-flipped", "app", flip(sa, 300), "tampered", s=slug, v=version)
    add("app-other-slug", "app", sa, "tampered", s="plainx", v=version, claim=True)
    add("app-other-version", "app", sa, "tampered", s=slug, v="9.9.9", claim=True)
    body_len = orbsign.parse_app_trailer(sa)[0]
    crc_bad = bytearray(sa)
    crc_bad[-12] ^= 0xFF
    add("app-crc-wrong", "app", bytes(crc_bad), "damaged", s=slug, v=version)
    sl63 = rebuild_app_trailer(sa, lambda r: [[r[0][0], r[0][1], 63, r[0][3], r[0][4]]])
    add("app-siglen-63", "app", sl63, "damaged", s=slug, v=version)
    c0 = bytearray(sa)
    c0[body_len] = 0
    add("app-count-0", "app", bytes(c0), "damaged", s=slug, v=version)
    bp = bytearray(sa)
    struct.pack_into("<I", bp, len(bp) - 16, 99999)
    add("app-blocklen-past", "app", bytes(bp), "damaged", s=slug, v=version)
    gap = sa[:len(sa) - 16] + b"\x00" + sa[len(sa) - 16:]
    add("app-gap-byte", "app", gap, "damaged", s=slug, v=version)
    two = rebuild_app_trailer(su, lambda r: r + list(orbsign.parse_app_trailer(sa)[1]))
    add("app-two-untrusted-a", "app", two, "ok app", s=slug, v=version)
    bad_b = [list(x) for x in orbsign.parse_app_trailer(sb)[1]]
    bad_b[0][4] = bytes(b ^ 0xFF for b in bad_b[0][4][:16]) + bad_b[0][4][16:]
    mix = rebuild_app_trailer(sa, lambda r: r + bad_b)
    add("app-a-good-b-bad", "app", mix, "tampered", s=slug, v=version)
    sums = ("a" * 64 + "  file.bin\n").encode()
    tag = "v9.9.9-k1test"
    spath = os.path.join(workdir, "v-sums.txt")
    sigpath = os.path.join(workdir, "v-sums.sig")
    with open(spath, "wb") as f:
        f.write(sums)
    orbsign.orb_cmd("sign-sums", ["--key", os.path.join(PRIVATE, "TEST-ONLY-release-a.pem"),
                                  "--tag", tag, spath, sigpath])
    add("sums-good", "sums", sums, "ok release", sig=open(sigpath, "rb").read(), tag=tag)
    base = build_image([b"A" * 1024, b"B" * 512])
    add("image-unsigned", "image", pad_image(base), "unsigned")
    add("image-release-a", "image",
        sign_image_bytes(base, ["TEST-ONLY-release-a.pem"], workdir=workdir), "ok release")
    add("image-release-b-aonly", "image",
        sign_image_bytes(base, ["TEST-ONLY-release-b.pem"], workdir=workdir),
        "untrusted", keys="a-only")
    for p in (spath, sigpath):
        os.path.exists(p) and os.unlink(p)
    return out


def write_vectors(cases, outdir):
    os.makedirs(outdir, exist_ok=True)
    index = {"format": 1, "cases": []}
    for c in cases:
        fn = None
        if c.get("kind") == "sums":
            fn = c["name"] + ".txt"
            open(os.path.join(outdir, fn), "wb").write(c["file"])
            sigfn = c["name"] + ".sig"
            open(os.path.join(outdir, sigfn), "wb").write(c["sig"])
            index["cases"].append({"name": c["name"], "kind": "sums", "file": fn,
                                   "sig": sigfn, "tag": c["tag"],
                                   "keys": c["keys"], "expect": c["expect"]})
            continue
        fn = c["name"] + (".orbapp" if c["kind"] == "app" else ".bin")
        open(os.path.join(outdir, fn), "wb").write(c["file"])
        e = {"name": c["name"], "kind": c["kind"], "file": fn,
             "keys": c["keys"], "expect": c["expect"]}
        if c.get("slug") is not None:
            e["slug"] = c["slug"]
        if c.get("version") is not None:
            e["version"] = c["version"]
        if c.get("claim"):
            e["claim"] = True
        index["cases"].append(e)
    open(os.path.join(outdir, "vectors.json"), "w").write(json.dumps(index, indent=1) + "\n")
    return index


def check_vectors(drivers, vecdir=None):
    vecdir = vecdir or K1DIR
    index = json.load(open(os.path.join(vecdir, "vectors.json")))
    for c in index["cases"]:
        path = os.path.join(vecdir, c["file"])
        kd = AONLY if c["keys"] == "a-only" else TRUSTED
        drv = drivers["a-only" if c["keys"] == "a-only" else "trusted"]
        expect = c["expect"]
        if c["kind"] == "sums":
            spath, gpath = path, os.path.join(vecdir, c["sig"])
            code, line = py_line("verify-sums",
                                 ["--keys-dir", kd, "--tag", c["tag"], spath, gpath])
            ok = (line == expect or line.startswith(expect + " ")) if expect.startswith("ok") \
                else expect_of(line) == expect
            check("vec py " + c["name"], ok, line)
            continue
        if c["kind"] == "app":
            if c.get("claim"):  # the claim is the driver's and the library's, not the CLI's
                line = drv.verdict("app", path, c.get("slug", ""), c.get("version", ""))
                ok = expect_of(line) == expect
                check("vec c  " + c["name"], ok, "got %r want %r" % (line, expect))
                pline = claim_line(path, kd, c.get("slug", ""), c.get("version", ""))
                check("vec py " + c["name"], expect_of(pline) == expect,
                      "got %r want %r" % (pline, expect))
                continue
            check_pair(drv, "vec " + c["name"],
                       ("app", path, c.get("slug", ""), c.get("version", "")),
                       "verify-app", ["--keys-dir", kd, path], expect)
        else:
            check_pair(drv, "vec " + c["name"], ("fw", path),
                       "verify-image", ["--keys-dir", kd, path], expect)


# ---- the PSRAM working-set heap accounting (--heap) ---------------------------

def heap_cases(workdir, libdir, incdir):
    """Every signature check must return every byte it took. The driver wraps
    calloc/free around just the check (tools/host_sig_driver.c), built without
    sanitizers so nothing but mbedTLS and orb_sig moves the numbers. The
    firmware case is the RSA-3072 release key, the app case the P-256 app key —
    the two working sets the board switches to PSRAM under a scope."""
    exe = os.path.join(workdir, "driver-heap")
    build_driver(TRUSTED, exe, libdir, incdir, san=False,
                 ldextra=["-Wl,--wrap=calloc", "-Wl,--wrap=free"])
    drv = Driver(exe, "heap")
    plain = open(os.path.join(FIX, "plain.orbapp"), "rb").read()
    slug, version = parse_header_app(os.path.join(FIX, "plain.orbapp"))
    base = build_image([b"A" * 1024, b"B" * 512])
    sra = sign_image_bytes(base, ["TEST-ONLY-release-a.pem"], workdir=workdir)
    sa = app_sign_bytes(plain, ["TEST-ONLY-app-a.pem"], workdir=workdir)
    cases = []
    def put(name, args, data, expect, ran_check):
        path = os.path.join(workdir, "heap-" + name)
        with open(path, "wb") as f:
            f.write(data)
        cases.append((name, args, path, expect, ran_check))
    put("fw-rsa3072-ok", ("heapfw",), sra, "ok release", True)
    put("fw-rsa3072-unsigned", ("heapfw",), pad_image(base), "unsigned", False)
    put("fw-rsa3072-tampered", ("heapfw",), flip(sra, 100), "tampered", True)
    put("app-p256-ok", ("heapapp",), sa, "ok app", True)
    put("app-p256-unsigned", ("heapapp",), plain, "unsigned", False)
    put("app-p256-tampered", ("heapapp",), flip(sa, 300), "tampered", True)
    for name, verb, path, expect, ran_check in cases:
        argv = list(verb) + [path]
        if verb[0] == "heapapp":
            argv += [slug, version]
        rc, out, err = drv.raw(*argv)
        lines = out.strip().splitlines()
        want_ok = expect.startswith("ok")
        got = lines[0] if lines else "io"
        ok = (got == expect or got.startswith(expect + " ")) if want_ok \
            else expect_of(got) == expect
        check("heap verdict " + name, ok,
              "got %r want %r (%s)" % (lines[:1], expect, err[-200:]))
        m = [ln for ln in lines if ln.startswith("heap: ")]
        check("heap line " + name, len(m) == 1, out[-200:])
        if not m:
            continue
        g = dict(p.split("=", 1) for p in m[0].split()[1:])
        peak, allocs, live = int(g["peak"]), int(g["allocs"]), int(g["live_after"])
        check("heap live_after==0 " + name, live == 0, m[0])
        check("heap allocs seen " + name, allocs > 0 if ran_check else True,
              "the wrap caught nothing: %s" % m[0])
        if ran_check:
            check("heap peak plausible " + name, 256 <= peak <= 8 * 1024 * 1024, m[0])
        print("heap: %s peak=%d allocs=%d live_after=%d" % (name, peak, allocs, live))


# ---- the sanitizer soak (--soak N) ---------------------------------------------

def leak_proof(drv):
    """The soak is only worth running if LeakSanitizer actually reports the
    leak this build makes on purpose. Prove it first; refuse if not."""
    rc, out, err = drv.raw("--leakproof")
    blob = out + err
    if rc == 0 or "LeakSanitizer" not in blob:
        sys.exit("host_sig_test: LeakSanitizer is not active here "
                 "(--leakproof exited %d, no report) — refusing to soak" % rc)
    print("soak: LeakSanitizer reported the deliberate leak (proof holds)")


def soak(rounds, workdir, libdir, incdir):
    """Every fixture vector, N times, under ASan+UBSan+LSan: the check runs
    thousands of times per orb-day on a hub-driven OTA fleet, and one lost
    allocation per check is a board that wedges at 3 a.m."""
    exe = os.path.join(workdir, "driver-soak")
    build_driver(TRUSTED, exe, libdir, incdir, san=True)
    exe_aonly = os.path.join(workdir, "driver-soak-aonly")
    build_driver(AONLY, exe_aonly, libdir, incdir, san=True)
    drv = Driver(exe, "soak")
    leak_proof(drv)
    vdir = os.path.join(workdir, "soak-vec")
    os.makedirs(vdir, exist_ok=True)
    todo = []
    for c in vector_cases(workdir):
        if c["kind"] == "sums":
            continue  # the sums checker is orbsign.py; orb_sig.c never runs it
        ext = ".orbapp" if c["kind"] == "app" else ".bin"
        path = os.path.join(vdir, c["name"] + ext)
        with open(path, "wb") as f:
            f.write(c["file"])
        argv = ["app", path, c.get("slug", ""), c.get("version", "")] \
            if c["kind"] == "app" else ["fw", path]
        todo.append((c["name"], argv, c["expect"],
                     exe_aonly if c["keys"] == "a-only" else exe))
    bad = 0
    for r in range(rounds):
        for name, argv, expect, which in todo:
            rc, out, err = Driver(which, "soak").raw(*argv)
            line = out.strip().splitlines()[0] if out.strip() else "io"
            ok = (line == expect or line.startswith(expect + " ")) \
                if expect.startswith("ok") else expect_of(line) == expect
            if not ok or "Sanitizer" in err:
                bad += 1
                print("FAIL soak r%d %s: rc=%d line=%r %s" % (r, name, rc, line,
                                                               err[-400:]))
        if bad:
            break
    check("soak %d rounds x %d vectors clean" % (rounds, len(todo)), bad == 0,
          "%d bad runs" % bad)
    print("soak: %d rounds x %d vectors, %d bad" % (rounds, len(todo), bad))


# ---- main ---------------------------------------------------------------------

def report():
    n, f = CHECKS[0], FAILS
    for line in f:
        print("FAIL " + line)
    print("host_sig_test: %d checks, %d failed" % (n, len(f)))
    return 1 if f else 0


def main(argv):
    if argv[:1] == ["--cli"]:
        out = argv[1]
        keys_dir = TRUSTED
        if "--keys-dir" in argv:
            keys_dir = argv[argv.index("--keys-dir") + 1]
        libdir, incdir = mbedtls_lib()
        build_driver(keys_dir, out, libdir, incdir)
        print("host_sig_test: built %s for %s" % (out, keys_dir))
        return 0
    if argv[:1] == ["--heap"]:
        libdir, incdir = mbedtls_lib()
        heap_cases(tempfile.mkdtemp(prefix="orb-sig-heap-"), libdir, incdir)
        return report()
    if argv[:1] == ["--soak"]:
        n = int(argv[1]) if len(argv) > 1 and argv[1].isdigit() else 0
        if n < 1:
            sys.exit("host_sig_test: --soak needs a round count, e.g. --soak 200")
        libdir, incdir = mbedtls_lib()
        soak(n, tempfile.mkdtemp(prefix="orb-sig-soak-"), libdir, incdir)
        return report()
    libdir, incdir = mbedtls_lib()
    workdir = tempfile.mkdtemp(prefix="orb-sig-suite-")
    drivers = {}
    for label, kd in (("trusted", TRUSTED), ("a-only", AONLY)):
        exe = os.path.join(workdir, "driver-" + label)
        build_driver(kd, exe, libdir, incdir)
        drivers[label] = Driver(exe, label)
    if "--gen-vectors" in argv:
        write_vectors(vector_cases(workdir), K1DIR)
        print("host_sig_test: vectors written to tests/fixtures/k1")
        return 0
    if "--check-vectors" in argv:
        check_vectors(drivers)
    else:
        firmware_cases(drivers, workdir)
        app_cases(drivers, workdir)
        paid_cases(drivers, workdir)
        short_rs_cases(drivers, workdir)
        sums_cases(workdir)
        version_cases(drivers)
        keylist_cases(workdir)
        espsecure_cases(drivers, workdir)
        vdir = os.path.join(workdir, "vec")
        os.makedirs(vdir, exist_ok=True)
        write_vectors(vector_cases(workdir), vdir)
        check_vectors(drivers, vdir)
        shutil.rmtree(workdir)
    n, f = CHECKS[0], FAILS
    for line in f:
        print("FAIL " + line)
    print("host_sig_test: %d checks, %d failed" % (n, len(f)))
    if f:
        return 1
    # the 120-check floor holds the FULL suite to docs/signing.md coverage; a
    # --check-vectors replay is only as long as the committed vectors are
    full_run = "--gen-vectors" not in argv and "--check-vectors" not in argv
    return 0 if (not full_run or n >= 120) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
