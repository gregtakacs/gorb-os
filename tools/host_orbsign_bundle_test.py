#!/usr/bin/env python3
"""host_orbsign_bundle_test.py — the release bundle signer, held to its contract (K1 step 5).

Run:  python3 tools/host_orbsign_bundle_test.py
Exit 0 = every case ok, and the last line says so. Stdlib plus cryptography, no network.

`orbsign.py sign-bundle` is what turns a packed release into a signed one: it signs the app
image member with sign-image's rules and writes it back into a copy of the bundle that adds
and removes nothing — every other member byte for byte, same order, same per-member
compression, same fixed date. Where the bundle records the app's size or sha256, signing
rewrites those claims: in flash.json when the bundle carries one, in the manifest wherever
it states them. A bundle without flash.json (the built-in one) gains no member: a plan this
tool invented would be a plan the hub's own reader could only deny. `verify-bundle` is
verify-image's verdict over that member plus every claim the bundle records about it.

The fixtures are real shapes, not descriptions of them: a well-formed ESP app image with
an app descriptor (so image_len, image_version and the pad rule all run over bytes a
bootloader would accept), a manifest and plan in the exact shape flashjson.go writes, and
the TEST-ONLY keys from tests/fixtures/keys — the same keys the C twin is tested with.
"""
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import orbsign  # noqa: E402

KEYS = os.path.join(ROOT, "tests", "fixtures", "keys")
PRIV_A = os.path.join(KEYS, "private", "TEST-ONLY-release-a.pem")
PRIV_B = os.path.join(KEYS, "private", "TEST-ONLY-release-b.pem")
PRIV_UNTRUSTED = os.path.join(KEYS, "private", "TEST-ONLY-untrusted-release.pem")
TRUSTED = os.path.join(KEYS, "trusted")
CHECKER = os.path.join(ROOT, "tools", "orb-manager", "packaging", "orb-firmware.sh")
KEY_ID_A = orbsign.key_id_of_der(orbsign.spki_der(orbsign.load_private(PRIV_A))).hex()


def make_app(version=b"v9.9.9+abcdef0", seg_len=2048):
    """A well-formed unsigned ESP app image: one segment whose payload opens with the
    app descriptor, no appended hash, and the padded trailing checksum byte."""
    body = bytearray(seg_len)
    body[0] = 0xE9
    struct.pack_into("<I", body, 0, 0xABCD5432)         # descriptor magic
    body[8:8 + 7] = b"gorb-os"                          # project name
    body[16:16 + len(version)] = version                # version field
    header = bytearray(24)
    header[0] = 0xE9
    header[1] = 1                                      # one segment
    header[23] = 0                                     # hash_appended
    struct.pack_into("<I", header, 4, 0x42000020)       # entry
    struct.pack_into("<HH", header, 8, 0x0002, 0x0000)  # wp2, flash
    struct.pack_into("<BHH", header, 12, 0x0F, 0, seg_len)
    seg = struct.pack("<I", 0x3C000000) + struct.pack("<I", len(body))
    out = bytes(header) + seg + bytes(body)
    pad = ((len(out) + 1 + 15) & ~15) - len(out)        # the checksum byte, last, on a line
    return out + b"\x00" * (pad - 1) + b"\xEF"


MANIFEST = json.dumps({
    "flash_settings": {"flash_mode": "dio", "flash_size": "16MB", "flash_freq": "80m"},
    "flash_files": {"0x0": "bootloader/bootloader.bin", "0x8000": "partition_table/partition-table.bin",
                    "0x11000": "ota_data_initial.bin", "0x20000": "gorb-os.bin"},
}, indent=4).encode() + b"\n"


# The same manifest in the richer shape some packagers write: role entries beside the
# flash_files map, with the app's facts stated. The sizes and digest here are the
# unsigned bundle's or plain wrong — exactly what signing must replace.
CLAIMED_MANIFEST = json.dumps({
    "flash_settings": {"flash_mode": "dio", "flash_size": "16MB", "flash_freq": "80m"},
    "flash_files": {"0x0": "bootloader/bootloader.bin", "0x8000": "partition_table/partition-table.bin",
                    "0x11000": "ota_data_initial.bin", "0x20000": "gorb-os.bin"},
    "app": {"offset": "0x20000", "file": "gorb-os.bin", "encrypted": "false",
            "size": 1, "sha256": "0" * 64},
    "bootloader": {"offset": "0x0", "file": "bootloader/bootloader.bin", "encrypted": "false",
                   "size": 600, "sha256": hashlib.sha256(b"\xE9" + bytes(599)).hexdigest()},
}, indent=4).encode() + b"\n"


def plan_doc(images, version="v9.9.9"):
    """flash.json exactly as flashjson.go writes it: the two plans share one image list."""
    def entry(name, off, blob):
        return {"file": name, "offset": "0x%x" % off, "size": len(blob),
                "sha256": hashlib.sha256(blob).hexdigest()}
    imgs = [entry(n, o, b) for n, o, b in images]
    return (json.dumps({
        "format": 1, "version": version, "chip": "esp32s3",
        "flash": {"mode": "dio", "size": "16MB", "freq": "80m"},
        "plans": {"full": {"erase": "chip", "images": imgs},
                  "update": {"erase": "none", "keep": ["nvs", "phy_init", "storage", "assets", "apps"],
                             "images": imgs}},
    }, indent=2, ensure_ascii=False) + "\n").encode()


class Bundle:
    """The members a release zip carries, in the order orbpack writes them."""

    def __init__(self, app=None, app_name="images/gorb-os.bin", app_off=0x20000,
                 plan=True, manifest=True, store=(), manifest_raw=None):
        self.members = []
        self.app = app if app is not None else make_app()
        bootloader = b"\xE9" + bytes(599)
        parttable = b"\xE9\x02" + bytes(3070)
        otadata = b"\xAA\xFF" + bytes(8190)
        self.images = [("images/bootloader/bootloader.bin", 0x0, bootloader),
                       ("images/partition_table/partition-table.bin", 0x8000, parttable),
                       ("images/ota_data_initial.bin", 0x11000, otadata),
                       (app_name, app_off, self.app)]
        if plan:
            self.members.append(("flash.json", plan_doc(self.images), False))
        if manifest:
            self.members.append(("flasher_args.json", manifest_raw or MANIFEST, False))
        for name, _off, blob in self.images:
            self.members.append((name, blob, name in store))

    def write(self, path):
        with zipfile.ZipFile(path, "w") as out:
            for name, blob, stored in self.members:
                info = zipfile.ZipInfo(name, (1980, 0, 0, 0, 0, 0))
                info.compress_type = zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED
                info.external_attr = 0
                out.writestr(info, blob)
        return path


class Suite:
    def __init__(self):
        self.fails = 0
        self.count = 0
        self.root = tempfile.mkdtemp(prefix="k1-5-host-")

    def path(self, name):
        return os.path.join(self.root, name)

    def ok(self, case):
        print("ok   %s" % case)

    def fail(self, case, why):
        self.fails += 1
        print("FAIL %s: %s" % (case, why))

    def run(self, case, fn):
        self.count += 1
        try:
            fn(self)
        except AssertionError as exc:
            self.fail(case, exc)
        except Exception as exc:  # noqa: BLE001 - a crash fails the case, not the suite
            self.fail(case, "%s: %s" % (type(exc).__name__, exc))
        else:
            self.ok(case)

    def close(self):
        shutil.rmtree(self.root, ignore_errors=True)
        print("%d cases, %d failed" % (self.count, self.fails))
        return 1 if self.fails else 0


def call(args):
    """One orbsign.py run, as the workflows and the verify script call it."""
    return subprocess.run([sys.executable, os.path.join(HERE, "orbsign.py")] + args,
                          capture_output=True, text=True)


def sign(suite, bundle, keys=(PRIV_A,), name="bundle.zip"):
    src = bundle.write(suite.path(name))
    dst = suite.path(name + ".signed")
    done = call(["sign-bundle"] + sum([["--key", k] for k in keys], []) + [src, dst])
    assert done.returncode == 0, "sign-bundle exit %d: %s%s" % (done.returncode, done.stdout, done.stderr)
    return src, dst


def members_of(path):
    with zipfile.ZipFile(path) as zf:
        return {i.filename: zf.read(i) for i in zf.infolist()}


def plan_of(path):
    return json.loads(members_of(path)["flash.json"].decode())


def app_entries(doc):
    return {name: [e for e in doc["plans"][name]["images"] if int(e["offset"], 16) == 0x20000]
            for name in ("full", "update")}


def case_round_trip(suite):
    src, dst = sign(suite, Bundle())
    done = call(["verify-bundle", "--keys-dir", TRUSTED, dst])
    assert done.returncode == 0, repr(done.stdout + done.stderr)
    assert done.stdout == "ok release %s\n" % KEY_ID_A, repr(done.stdout)
    assert done.stderr == "", repr(done.stderr)


def case_second_signing_refused(suite):
    src, dst = sign(suite, Bundle())
    done = call(["sign-bundle", "--key", PRIV_A, dst, suite.path("twice.zip")])
    assert done.returncode != 0, "a signed bundle was signed again"
    assert "already signed" in done.stderr, repr(done.stderr)


def case_no_app_refused(suite):
    b = Bundle(app=None, app_name="images/sensor.bin", app_off=0x40000)
    src = b.write(suite.path("noapp.zip"))
    done = call(["sign-bundle", "--key", PRIV_A, src, suite.path("noapp.signed")])
    assert done.returncode != 0, "a bundle with no app image was signed"
    assert "no app image" in done.stderr, repr(done.stderr)


def case_two_candidates_refused(suite):
    b = Bundle(app=None, app_name="images/alt.bin", app_off=0x20000)
    b.images.append(("images/second.bin", 0x20000, make_app(version=b"v9.9.9+bbbbbbb")))
    b.members = [m for m in b.members if not m[0].endswith("alt.bin")]
    b.members.append(("images/second.bin", b.images[-1][2], False))
    b.members[0] = ("flash.json", plan_doc(b.images[:5]), False)  # plan names both at 0x20000
    src = b.write(suite.path("two.zip"))
    done = call(["sign-bundle", "--key", PRIV_A, src, suite.path("two.signed")])
    assert done.returncode != 0, "a bundle with two app candidates was signed"
    assert "ambiguous" in done.stderr, repr(done.stderr)


def case_escaping_member_refused(suite):
    src = suite.path("escape.zip")
    with zipfile.ZipFile(src, "w") as out:
        out.writestr("images/gorb-os.bin", make_app())
        out.writestr("../escape.bin", b"x")
    done = call(["sign-bundle", "--key", PRIV_A, src, suite.path("escape.signed")])
    assert done.returncode != 0, "a bundle with an escaping member was signed"
    assert "outside" in done.stderr, repr(done.stderr)
    assert not os.path.exists(suite.path("escape.signed")), "a refusal still wrote its output"
    src = suite.path("dotzip.zip")
    with zipfile.ZipFile(src, "w") as out:
        out.writestr("./images/gorb-os.bin", make_app())
    done = call(["sign-bundle", "--key", PRIV_A, src, suite.path("dotzip.signed")])
    assert done.returncode != 0 and "points out of the directory" in done.stderr, repr(done.stderr)


def case_flash_json_rewritten_both_plans(suite):
    b = Bundle()
    src, dst = sign(suite, b)
    doc = plan_of(dst)
    blob = members_of(dst)["images/gorb-os.bin"]
    for name, entries in app_entries(doc).items():
        assert len(entries) == 1, "%s plan lost its app entry" % name
        e = entries[0]
        assert e["size"] == len(blob), "%s plan kept the unsigned size" % name
        assert e["sha256"] == hashlib.sha256(blob).hexdigest(), "%s plan kept the unsigned digest" % name
    for name in ("full", "update"):
        other = [(e["file"], e["offset"], e["size"], e["sha256"])
                 for e in plan_of(src)["plans"][name]["images"] if e["offset"] != "0x20000"]
        kept = [(e["file"], e["offset"], e["size"], e["sha256"])
                for e in doc["plans"][name]["images"] if e["offset"] != "0x20000"]
        assert kept == other, "%s plan moved entries it was not asked to touch: %r" % (name, kept)


def case_plan_less_bundle_gains_no_member(suite):
    """The built-in bundle's shape, signed: the app is the only member that moves,
    and no member is ever added — the hub's own reader may only see plans the pack
    step wrote."""
    src = sign(suite, Bundle(plan=False), name="planless.zip")[0]
    dst = suite.path("planless.signed")
    done = call(["sign-bundle", "--key", PRIV_A, src, dst])
    assert done.returncode == 0, repr(done.stdout + done.stderr)
    zin, zout = zipfile.ZipFile(src), zipfile.ZipFile(dst)
    assert [i.filename for i in zout.infolist()] == [i.filename for i in zin.infolist()], \
        "sign-bundle added or moved a member"
    assert "flash.json" not in members_of(dst), "a planless bundle grew a plan"
    members_in, members_out = members_of(src), members_of(dst)
    for name in members_in:
        if name != "images/gorb-os.bin":
            assert members_out[name] == members_in[name], \
                "%s did not survive signing byte for byte" % name
    assert members_out["images/gorb-os.bin"] != members_in["images/gorb-os.bin"], \
        "the app member came back unsigned"
    done = call(["verify-bundle", "--keys-dir", TRUSTED, dst])
    assert done.stdout == "ok release %s\n" % KEY_ID_A, repr(done.stdout)


def case_manifest_claims_rewritten_where_recorded(suite):
    """A manifest that states the app's size and sha256 has both replaced and nothing
    else moved — and the same claim left stale again is tampered, not ok."""
    src, dst = sign(suite, Bundle(manifest_raw=CLAIMED_MANIFEST), name="claimed.zip")
    man = json.loads(members_of(dst)["flasher_args.json"])
    blob = members_of(dst)["images/gorb-os.bin"]
    plain = json.loads(CLAIMED_MANIFEST)
    assert man["app"]["size"] == len(blob), "the manifest kept a false app size"
    assert man["app"]["sha256"] == hashlib.sha256(blob).hexdigest(), "the manifest kept a false app digest"
    assert man["bootloader"] == plain["bootloader"], "a role entry it was not asked to touch moved"
    assert man["flash_files"] == plain["flash_files"], "flash_files moved"
    assert man["flash_settings"] == plain["flash_settings"], "flash_settings moved"
    done = call(["verify-bundle", "--keys-dir", TRUSTED, dst])
    assert done.stdout == "ok release %s\n" % KEY_ID_A, repr(done.stdout)
    rewrite_zip(dst, {"flasher_args.json": CLAIMED_MANIFEST})
    done = call(["verify-bundle", "--keys-dir", TRUSTED, dst])
    assert done.returncode == 1 and done.stdout.startswith("tampered:"), \
        "a manifest frozen at a false claim passed verify-bundle: " + repr(done.stdout)


def case_untouched_members_byte_identical(suite):
    b = Bundle(store=("images/ota_data_initial.bin",))
    src, dst = sign(suite, b)
    zin = zipfile.ZipFile(src)
    zout = zipfile.ZipFile(dst)
    assert [i.filename for i in zout.infolist()] == [i.filename for i in zin.infolist()], \
        "member order moved"
    for a, bb in zip(zin.infolist(), zout.infolist()):
        if a.filename in ("flash.json", "images/gorb-os.bin"):
            continue
        assert zout.read(bb) == zin.read(a), "%s did not survive byte for byte" % a.filename
        assert a.compress_type == bb.compress_type, "%s changed compression method" % a.filename
        assert a.date_time == bb.date_time, "%s lost the fixed member date" % a.filename
    assert zout.getinfo("images/ota_data_initial.bin").compress_type == zipfile.ZIP_STORED, \
        "a stored member came back deflated"
    assert zout.getinfo("images/gorb-os.bin").compress_type == zipfile.ZIP_DEFLATED


def case_plan_not_naming_the_app_refused(suite):
    b = Bundle()
    doc = json.loads(dict((n, blob) for n, blob, _ in b.members)["flash.json"])
    for plan in doc["plans"].values():
        for e in plan["images"]:
            if e["offset"] == "0x20000":
                e["file"] = "images/renamed-os.bin"
    b.members[0] = ("flash.json", json.dumps(doc, indent=2, ensure_ascii=False).encode() + b"\n", False)
    src = b.write(suite.path("lying.zip"))
    done = call(["sign-bundle", "--key", PRIV_A, src, suite.path("lying.signed")])
    assert done.returncode != 0, "a plan that ignores its own app member was signed anyway"
    assert "names no" in done.stderr, repr(done.stderr)


def case_offset_tiebreak_rewrites_by_name(suite):
    b = Bundle(app_name="images/renamed-os.bin")
    src, dst = sign(suite, b)
    doc = plan_of(dst)
    blob = members_of(dst)["images/renamed-os.bin"]
    e = app_entries(doc)["full"][0]
    assert e["file"] == "images/renamed-os.bin" and e["size"] == len(blob) \
        and e["sha256"] == hashlib.sha256(blob).hexdigest()
    done = call(["verify-bundle", "--keys-dir", TRUSTED, dst])
    assert done.stdout == "ok release %s\n" % KEY_ID_A, repr(done.stdout)


def case_unsigned_exit_three(suite):
    src = Bundle().write(suite.path("plain.zip"))
    done = call(["verify-bundle", "--keys-dir", TRUSTED, src])
    assert done.returncode == 3, "unsigned exited %d, not 3" % done.returncode
    assert done.stdout == "unsigned\n", repr(done.stdout)


def case_untrusted_key_verdict(suite):
    _src, dst = sign(suite, Bundle(), keys=(PRIV_UNTRUSTED,), name="untrusted.zip")
    done = call(["verify-bundle", "--keys-dir", TRUSTED, dst])
    assert done.returncode == 1, "untrusted exited %d, not 1" % done.returncode
    assert done.stdout == "untrusted\n", repr(done.stdout)


def case_second_trusted_key_ok(suite):
    _src, dst = sign(suite, Bundle(), keys=(PRIV_B,), name="next.zip")
    done = call(["verify-bundle", "--keys-dir", TRUSTED, dst])
    assert done.stdout == "ok release 815e93d09e20e8db40bebc086b920c48e6b953bc9833065e31852821a4161b98\n", \
        repr(done.stdout)


def case_two_keys_one_verdict(suite):
    _src, dst = sign(suite, Bundle(), keys=(PRIV_A, PRIV_B), name="two-key.zip")
    done = call(["verify-bundle", "--keys-dir", TRUSTED, dst])
    assert done.returncode == 0 and done.stdout.split() == ["ok", "release", KEY_ID_A], repr(done.stdout)


def case_fourth_key_refused(suite):
    src = Bundle().write(suite.path("four.zip"))
    done = call(["sign-bundle", "--key", PRIV_A, "--key", PRIV_A, "--key", PRIV_A,
                 "--key", PRIV_A, src, suite.path("four.signed")])
    assert done.returncode != 0 and "at most three" in done.stderr, repr(done.stderr)


def case_ec_key_refused(suite):
    ec_key = None
    for n in sorted(os.listdir(os.path.join(KEYS, "private"))):
        if n.startswith("TEST-ONLY-app-") and n.endswith(".pem"):
            ec_key = os.path.join(KEYS, "private", n)
            break
    assert ec_key, "no app (EC) private key in the fixtures to refuse"
    src = Bundle().write(suite.path("ec.zip"))
    done = call(["sign-bundle", "--key", ec_key, src, suite.path("ec.signed")])
    assert done.returncode != 0 and "RSA" in done.stderr, repr(done.stderr)


def case_missing_key_refused(suite):
    src = Bundle().write(suite.path("nokey.zip"))
    done = call(["sign-bundle", "--key", suite.path("nope.pem"), src, suite.path("nokey.signed")])
    assert done.returncode != 0 and "cannot read" in done.stderr, repr(done.stderr)


def flip(blob, at=100):
    b = bytearray(blob)
    b[at] ^= 0x01
    return bytes(b)


def rewrite_zip(path, edits):
    """Copy a bundle replacing named members — how a hostile or fumbled download looks."""
    src = members_of(path)
    order = [i.filename for i in zipfile.ZipFile(path).infolist()]
    with zipfile.ZipFile(path, "w") as out:
        for name in order:
            info = zipfile.ZipInfo(name, (1980, 0, 0, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            out.writestr(info, edits.get(name, src[name]))


def case_flipped_app_is_tampered(suite):
    _src, dst = sign(suite, Bundle())
    members = members_of(dst)
    rewrite_zip(dst, {"images/gorb-os.bin": flip(members["images/gorb-os.bin"])})
    done = call(["verify-bundle", "--keys-dir", TRUSTED, dst])
    assert done.returncode == 1, "a flipped app byte passed verify-bundle"
    assert done.stdout.startswith("tampered:"), repr(done.stdout)


def case_stale_plan_digest_is_tampered(suite):
    _src, dst = sign(suite, Bundle())
    doc = plan_of(dst)
    for plan in doc["plans"].values():
        for e in plan["images"]:
            if int(e["offset"], 16) == 0x20000:
                e["sha256"] = hashlib.sha256(make_app()).hexdigest()  # the unsigned digest
    rewrite_zip(dst, {"flash.json": json.dumps(doc, indent=2, ensure_ascii=False).encode() + b"\n"})
    done = call(["verify-bundle", "--keys-dir", TRUSTED, dst])
    assert done.returncode == 1, "a plan frozen at the unsigned digest passed verify-bundle"
    assert done.stdout.startswith("tampered:") and "sha256" in done.stdout, repr(done.stdout)


def case_stale_plan_size_is_tampered(suite):
    _src, dst = sign(suite, Bundle())
    doc = plan_of(dst)
    for plan in doc["plans"].values():
        for e in plan["images"]:
            if int(e["offset"], 16) == 0x20000:
                e["size"] = e["size"] - 4096
    rewrite_zip(dst, {"flash.json": json.dumps(doc, indent=2, ensure_ascii=False).encode() + b"\n"})
    done = call(["verify-bundle", "--keys-dir", TRUSTED, dst])
    assert done.returncode == 1, "a plan frozen at the unsigned size passed verify-bundle"
    assert done.stdout.startswith("tampered:") and "bytes" in done.stdout, repr(done.stdout)


def case_passes_the_release_checker(suite):
    """orb-firmware.sh --check is the contract: a signed bundle that carries a plan
    must pass it, and a signed bundle without one must be refused for exactly the
    reason its unsigned source is refused — signing changes the app's bytes, never
    which members the file claims to hold."""
    _src, dst = sign(suite, Bundle(), name="rewritten.zip")
    done = subprocess.run(["bash", CHECKER, "--check", dst], capture_output=True, text=True)
    assert done.returncode == 0, "--check refused the signed bundle: %s%s" % (done.stdout, done.stderr)
    _src, dst = sign(suite, Bundle(plan=False), name="planless.zip")
    refused = subprocess.run(["bash", CHECKER, "--check", dst], capture_output=True, text=True)
    unsigned = Bundle(plan=False).write(suite.path("planless.unsigned.zip"))
    baseline = subprocess.run(["bash", CHECKER, "--check", unsigned], capture_output=True, text=True)
    assert refused.returncode != 0, "--check accepted a signed bundle with no plan"
    assert baseline.returncode != 0, "--check accepted a bundle with no plan at all"
    want = "holds no flash.json"
    assert want in refused.stderr and want in baseline.stderr, \
        "signed planless: %r; unsigned planless: %r" % (refused.stderr, baseline.stderr)


def case_usage_refused(suite):
    for args in (["sign-bundle", "a.zip", "b.zip"], ["sign-bundle", "--key"],
                 ["verify-bundle"], ["verify-bundle", "--keys-dir"],
                 ["sign-bundle", "--key", PRIV_A, "only-one.zip"]):
        done = call(args)
        assert done.returncode == 1 and "wants" in done.stderr, "%r: %s%s" % (args, done.stdout, done.stderr)


def case_refused_output_never_written(suite):
    src = Bundle(app=None, app_name="images/sensor.bin", app_off=0x40000).write(suite.path("later.zip"))
    dst = suite.path("later.signed")
    done = call(["sign-bundle", "--key", PRIV_A, src, dst])
    assert done.returncode != 0 and not os.path.exists(dst), "a refusal wrote its output anyway"


def main():
    suite = Suite()
    suite.run("sign, then verify-bundle says ok release <id>", case_round_trip)
    suite.run("a signed bundle refuses to be signed again", case_second_signing_refused)
    suite.run("a bundle with no app image is refused", case_no_app_refused)
    suite.run("two images at the app offset are refused as ambiguous", case_two_candidates_refused)
    suite.run("a member path that escapes the zip is refused", case_escaping_member_refused)
    suite.run("flash.json is rewritten in both plans, and only there", case_flash_json_rewritten_both_plans)
    suite.run("a bundle with no flash.json gains none, and only the app moves",
              case_plan_less_bundle_gains_no_member)
    suite.run("manifest claims about the app are rewritten where recorded, stale ones tampered",
              case_manifest_claims_rewritten_where_recorded)
    suite.run("untouched members are byte-identical, in order, per-member compression kept",
              case_untouched_members_byte_identical)
    suite.run("a plan that ignores its own app member is refused", case_plan_not_naming_the_app_refused)
    suite.run("an app renamed out of the manifest is picked by offset", case_offset_tiebreak_rewrites_by_name)
    suite.run("an unsigned bundle says unsigned and exits 3", case_unsigned_exit_three)
    suite.run("an untrusted key says untrusted and exits 1", case_untrusted_key_verdict)
    suite.run("the second release key verifies ok", case_second_trusted_key_ok)
    suite.run("two keys sign, one verdict wins", case_two_keys_one_verdict)
    suite.run("a fourth --key is refused", case_fourth_key_refused)
    suite.run("an EC app key is refused by sign-bundle", case_ec_key_refused)
    suite.run("a key that is not there is refused", case_missing_key_refused)
    suite.run("a flipped app byte is tampered", case_flipped_app_is_tampered)
    suite.run("a stale plan digest is tampered", case_stale_plan_digest_is_tampered)
    suite.run("a stale plan size is tampered", case_stale_plan_size_is_tampered)
    suite.run("the checker accepts the signed planned bundle, and refuses the planless one as it refuses the unsigned",
              case_passes_the_release_checker)
    suite.run("bad argv is refused with a want", case_usage_refused)
    suite.run("a refusal writes no output file", case_refused_output_never_written)
    return suite.close()


if __name__ == "__main__":
    sys.exit(main())
