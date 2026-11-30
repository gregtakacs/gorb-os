#!/usr/bin/env bash
# orb-firmware.sh — the firmware file a gorb-os release attaches: the images idf.py
# built, the manifest that names their offsets, and the flash plan generated from
# them (docs/design.md §14.1 step 2, docs/specs/o0-design.md). The site's /setup page
# is the reader this file exists for: it hands a browser the same plan Orb Manager
# flashes, so nothing has to re-derive offsets from a manifest in JavaScript.
#
#   orb-firmware.sh <os version> <out dir> [<build dir>]
#       Builds <out dir>/orb-firmware-<v>.zip and nothing else. <os version> is the OS
#       release as version.txt writes it, with or without the v (v1.8.4 and 1.8.4 name
#       one file); a rebuild tag's -N suffix belongs to the hub's tag and is refused
#       here, because the asset for v1.8.4-2 is still orb-firmware-v1.8.4.zip.
#       <build dir> defaults to the repo's build and must hold flasher_args.json: this
#       script never runs idf.py itself. Sourcing export.sh from inside a script is how
#       a build half-happens and a release ships yesterday's bytes, so the caller
#       builds (make firmware-release, or the release workflow's firmware job) and this
#       script packs what the build left behind.
#   orb-firmware.sh --check <zip>...
#       Re-reads an already-built asset and refuses it: every sha256 in flash.json
#       against the member beside it, both plans against each other and against the
#       manifest, the geometry of every write, and the hostile numbers a hand-edited
#       file can carry. Exit 1 with the reason on stderr.
#   orb-firmware.sh --self-test
#       Builds the good asset and every hostile one in a temporary directory, runs
#       --check against each, and reports ok only when the good one passed and all of
#       the others were refused for the reason they were built for. The refusals are
#       the test's subject, so a check that stops working fails the release build.
#
# The file is reproducible: orbpack writes the zip with fixed member dates and the
# plan is a pure function of the build, so two runs over one build dir give one
# sha256 and a release's sha256sums.txt names the file rather than the minute it was
# packed. This script proves that every time it runs, by packing twice and comparing
# the digests — one extra pack is the cheapest place for a stray timestamp to surface.
#
# What --check refuses, it refuses before anything is written anywhere: it opens no
# file for writing and no port, and it has no serial code in it at all. The hub is not
# in this path; a person with a cable and the release file is (docs/design.md §14.1).
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
pkg=$(dirname "$here")                        # tools/orb-manager
repo=$(cd "$pkg/../.." && pwd)                 # the repo root, where build/ lives

die() { echo "orb-firmware.sh: $*" >&2; exit 1; }

# The temporary directories, in one global and one trap: an EXIT trap that reads a local
# dies on set -u when the shell leaves the function that owned it, and a script that
# cannot clean up after itself leaves fixtures in someone's /tmp.
o0_tmp=""
o0_clean() {
  if [ -n "$o0_tmp" ]; then rm -rf "$o0_tmp"; fi
}
trap o0_clean EXIT INT TERM

usage() {
  printf '%s\n' 'usage: orb-firmware.sh <os version> <out dir> [<build dir>]' \
    '       orb-firmware.sh --check <zip>...' \
    '       orb-firmware.sh --self-test'
}

# Every read-side rule lives in one Python program, so the pack step, --check and
# --self-test all answer to the same code: three callers, one set of refusals, no way
# for the workflow's check to be softer than the one a laptop runs. Python is what
# ESP-IDF itself runs on, so the container that built the asset already has it.
run_py() {
  command -v python3 >/dev/null 2>&1 ||
    die "no python3 on PATH: reading a release asset's flash plan needs it"
  python3 - "$@" <<'PY'

"""Read side of a gorb-os release's firmware file: check one asset, or build the
fixtures --self-test runs against this same code. One program, so the pack step, the
workflow's way-out check and a laptop's --check cannot drift apart.

The rules mirror internal/firmware (the caps are its maxBundle, maxZipEntries and
maxExpanded; the offset and digest forms are flashjson.go's). They are repeated here as
numbers on purpose: whoever holds a downloaded zip has no checkout to read.
"""
import hashlib
import io
import json
import os
import posixpath
import re
import sys
import warnings
import zipfile

# The duplicate-member fixture is a real zip with a real problem, and zipfile answers it
# with a UserWarning that would sit in front of the refusal this mode exists to show.
warnings.simplefilter("ignore", UserWarning)

PLAN_NAME = "flash.json"
MANIFEST_NAME = "flasher_args.json"
IMAGE_DIR = "images/"
TOP_FILES = (PLAN_NAME, MANIFEST_NAME)
MAX_MEMBERS = 32             # firmware.maxZipEntries
MAX_MEMBER = 32 << 20        # firmware.maxBundle
MAX_EXPANDED = 48 << 20      # firmware.maxExpanded
RELEASE_CHIP = "esp32s3"     # firmware.ReleaseChip
OFFSET_RE = re.compile(r"^0x(0|[1-9a-f][0-9a-f]*)$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
VERSION_RE = re.compile(r"^v[0-9]{1,2}\.[0-9]{1,2}\.[0-9]{1,2}$")


class Refuse(Exception):
    """One reason this file will not flash, phrased for the person holding it."""


def refuse(msg):
    raise Refuse(msg)


def pad4(n):
    return n if n % 4 == 0 else n + 4 - (n % 4)


def flash_capacity(word):
    """Bytes the file declares, read the way esprom.parseFlashSize reads the manifest's
    word: keep and detect mean the 16 MB this board ships, and anything unparseable means
    no write can be checked against the chip, which is a refusal and not a default."""
    text = (word or "").strip().upper()
    if text in ("", "KEEP", "DETECT"):
        return 16 << 20
    if not text.endswith("MB"):
        refuse("declares a flash size of %r, so no write in this plan can be checked against the chip" % word)
    try:
        return int(text[:-2]) << 20
    except ValueError:
        refuse("declares a flash size of %r, which is not a number of megabytes" % word)


def check_member_path(name):
    """The loader's defence, run over the archive instead of the plan: every member is a
    plain relative path, and every image sits under images/. A member that is not is not
    a firmware file, whatever it is called."""
    if not name:
        refuse("carries a member with no name at all")
    if name.startswith("/"):
        refuse("carries the absolute member path %r" % name)
    if "\\" in name or ":" in name:
        refuse("carries the member path %r, which is not a POSIX path" % name)
    if name.endswith("/"):
        clean = posixpath.normpath(name)
        if clean != "images" and not clean.startswith("images/"):
            refuse("holds the directory %s outside %s, where the release file keeps its images" % (name, IMAGE_DIR))
        return
    if posixpath.normpath(name) != name:
        refuse("carries the member path %r, which points out of the directory it names" % name)
    if name not in TOP_FILES and not name.startswith(IMAGE_DIR):
        refuse("holds the member %s outside %s, where the release file keeps its images" % (name, IMAGE_DIR))

def check(path):
    """Every rule a release asset has to pass before it is flashed, and the facts it says
    it carries. Returns the notes for the line that accepts it."""
    try:
        size = os.path.getsize(path)
    except OSError:
        refuse("no such file")
    if size > MAX_MEMBER:
        refuse("is %d bytes, past the %d MiB a firmware bundle may be" % (size, MAX_MEMBER >> 20))
    with open(path, "rb") as fh:
        raw = fh.read()
    if raw[:4] != b"PK\x03\x04":
        refuse("is not a zip archive: it starts with %s, and this file is a zip of the images and their flash plan" %
               (raw[:4].hex() if raw else "nothing at all"))
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as exc:
        refuse("is a zip archive cut short: %s" % exc)
    members = zf.infolist()
    if len(members) > MAX_MEMBERS:
        refuse("carries %d members, past the %d a release has: the manifest, the plan and the images" %
               (len(members), MAX_MEMBERS))
    total = sum(m.file_size for m in members)
    if total > MAX_EXPANDED:
        refuse("unpacks to %d bytes, past the %d MiB a firmware release expands under" % (total, MAX_EXPANDED >> 20))
    seen = set()
    for m in members:
        if m.filename in seen:
            refuse("holds the member %s twice, so one name means two different files" % m.filename)
        seen.add(m.filename)
        check_member_path(m.filename)
        if m.file_size > MAX_MEMBER:
            refuse("member %s unpacks to %d bytes, past the %d MiB a firmware bundle may be" %
                   (m.filename, m.file_size, MAX_MEMBER >> 20))

    data = {}
    for m in members:
        if m.is_dir():
            continue
        try:
            with zf.open(m) as fh:
                data[m.filename] = fh.read()
        except (zipfile.BadZipFile, EOFError) as exc:
            refuse("member %s does not unpack cleanly: %s" % (m.filename, exc))

    if PLAN_NAME not in data:
        refuse("holds no %s, so nothing in this file says what to flash or where to flash it" % PLAN_NAME)
    try:
        doc = json.loads(data[PLAN_NAME].decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        refuse("%s does not parse: %s" % (PLAN_NAME, exc))
    if not isinstance(doc, dict):
        refuse("%s is %s, not an object" % (PLAN_NAME, type(doc).__name__))
    check_envelope(doc)
    # A file named for one release that carries another is the mistake a moved artifact
    # makes, and the only claim about a release a reader can check without the repo.
    named = re.match(r"^orb-firmware-(v[0-9]{1,2}\.[0-9]{1,2}\.[0-9]{1,2})\.zip$", os.path.basename(path))
    if named and named.group(1) != doc["version"]:
        refuse("is named %s and carries version %s: one of the two is wrong about which release this is" %
               (os.path.basename(path), doc["version"]))
    capacity = check_flash(doc)
    entries = check_plans(doc)
    writes = check_entries(entries, data)
    check_geometry(writes, capacity, doc)
    check_against_manifest(doc, writes, data)
    return ["format 1", doc["version"], "%d images" % len(entries), "every digest matches its member"]


def check_envelope(doc):
    """The fields a reader uses to decide whether it can read the rest. format is the
    whole future-proofing rule of the format: an unknown number is refused by name and
    never half-read, which is what leaves room for K1's signed format 2."""
    if "format" not in doc:
        refuse('%s declares no "format", so a reader cannot tell which schema the rest is written in' % PLAN_NAME)
    fmt = doc["format"]
    if isinstance(fmt, bool) or not isinstance(fmt, int):
        refuse('%s declares "format" %r, which is not the number a format is' % (PLAN_NAME, fmt))
    if fmt != 1:
        refuse('%s declares format %d, which this reader does not know: it reads format 1, and a plan it cannot read '
               "in full is a plan it will not flash" % (PLAN_NAME, fmt))
    ver = doc.get("version")
    if not isinstance(ver, str) or not VERSION_RE.match(ver):
        refuse('%s declares version %r, which is not a v<major>.<minor>.<patch> release' % (PLAN_NAME, ver))
    chip = doc.get("chip")
    if chip != RELEASE_CHIP:
        refuse("%s declares chip %r, and this release is firmware for %s" % (PLAN_NAME, chip, RELEASE_CHIP))


def check_flash(doc):
    """The manifest's three words, and the capacity every write below is measured against."""
    fl = doc.get("flash")
    if not isinstance(fl, dict):
        refuse('%s declares no "flash" object, so the three words copied from the manifest are missing' % PLAN_NAME)
    for key in ("mode", "size", "freq"):
        word = fl.get(key)
        if not isinstance(word, str) or not word:
            refuse("%s declares flash %s as %r, and the manifest words it copies are text" % (PLAN_NAME, key, word))
    return flash_capacity(fl["size"])

def check_plans(doc):
    """Both plans, and the same images in both: §14.1's promise is one firmware for a
    foreign board and a returning one, so two lists that differ is the file lying."""
    plans = doc.get("plans")
    if not isinstance(plans, dict):
        refuse("%s declares no plans" % PLAN_NAME)
    out = {}
    for name in ("full", "update"):
        plan = plans.get(name)
        if not isinstance(plan, dict):
            refuse('%s declares no "%s" plan' % (PLAN_NAME, name))
        want = "chip" if name == "full" else "none"
        if plan.get("erase") != want:
            refuse("%s says its %s plan erases %r, and format 1 says %r: one board starts empty and the other keeps "
                   "its storage" % (PLAN_NAME, name, plan.get("erase"), want))
        if name == "full" and "keep" in plan:
            refuse('%s gives its full plan a "keep" list, which format 1 reserves for the update plan: a whole-chip '
                   "erase keeps nothing" % PLAN_NAME)
        if name == "update":
            keep = plan.get("keep")
            if not isinstance(keep, list) or "storage" not in keep:
                refuse('%s update plan does not keep "storage", the partition that holds the claim, the settings and '
                       "the apps" % PLAN_NAME)
        images = plan.get("images")
        if not isinstance(images, list) or not images:
            refuse("%s names no images in its %s plan" % (PLAN_NAME, name))
        out[name] = images

    def shape(images):
        return [tuple(e.get(k) for k in ("file", "offset", "size", "sha256")) if isinstance(e, dict) else e
                for e in images]

    if shape(out["full"]) != shape(out["update"]):
        refuse("%s full and update plans name different images: one release flashes one firmware to both boards" % PLAN_NAME)
    return out["full"]


def check_entries(entries, data):
    """Field shapes first, then the digests: each claim is checked against the member
    beside it, which is the only evidence a downloaded file can offer about itself."""
    writes = []
    for i, entry in enumerate(entries):
        if not isinstance(entry, dict):
            refuse("%s image %d of the full plan is %s, not an object" % (PLAN_NAME, i, type(entry).__name__))
        name, offset = entry.get("file"), entry.get("offset")
        size, digest = entry.get("size"), entry.get("sha256")
        if not isinstance(name, str) or not name:
            refuse("%s image %d of the full plan names no file" % (PLAN_NAME, i))
        if not isinstance(offset, str) or not OFFSET_RE.match(offset):
            refuse('%s gives %s an "offset" of %r: an offset is hex text like "0x1e400", quoted so that a bootloader '
                   "at 0x0 stays a place a reader can see" % (PLAN_NAME, name, offset))
        value = int(offset, 16)
        if value > 0xFFFFFFFF:
            refuse('%s gives %s an "offset" of %s, past the last address of a 32-bit SPI flash' %
                   (PLAN_NAME, name, offset))
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            refuse('%s gives %s a "size" of %r, which is not a byte count' % (PLAN_NAME, name, size))
        if not isinstance(digest, str) or not SHA_RE.match(digest):
            refuse('%s gives %s a "sha256" of %r, which is not 64 lowercase hex characters' % (PLAN_NAME, name, digest))
        if posixpath.isabs(name) or posixpath.normpath(name) != name or not name.startswith(IMAGE_DIR):
            refuse("%s names %r, which is not a member sitting under %s" % (PLAN_NAME, name, IMAGE_DIR))
        if name not in data:
            refuse("%s names %s in its full plan, which the zip does not hold" % (PLAN_NAME, name))
        blob = data[name]
        if len(blob) != size:
            refuse("%s says %s is %d bytes and the member beside it is %d" % (PLAN_NAME, name, size, len(blob)))
        got = hashlib.sha256(blob).hexdigest()
        if got != digest:
            refuse("%s says %s is sha256 %s and the member beside it digests to %s" % (PLAN_NAME, name, digest, got))
        writes.append((value, name, size))
    return writes


def check_geometry(writes, capacity, doc):
    """Low to high, nothing past the end, and no write landing inside the one before it
    once the flasher pads each to its 4-byte boundary (esprom.prepareImage)."""
    prev_offset = prev_end = None
    prev_file = ""
    for value, name, size in writes:
        end = value + pad4(size)
        if prev_offset is not None:
            if value < prev_end:
                refuse("%s: %s at 0x%x overlaps %s, which ends at 0x%x once padded to 4 bytes" %
                       (PLAN_NAME, name, value, prev_file, prev_end))
            if value <= prev_offset:
                refuse("%s: %s at 0x%x does not follow %s at 0x%x, so it overlaps it: a plan is ordered low offset to "
                       "high" % (PLAN_NAME, name, value, prev_file, prev_offset))
        if end > capacity:
            refuse("%s: %s at 0x%x ends at 0x%x, past the %s flash this file declares" %
                   (PLAN_NAME, name, value, end, doc["flash"]["size"]))
        prev_offset, prev_end, prev_file = value, end, name


def check_against_manifest(doc, writes, data):
    """The one claim that reaches outside flash.json: that the plan still describes the
    manifest it was generated from. A file may carry no manifest, and then there is
    nothing for it to disagree with."""
    raw = data.get(MANIFEST_NAME)
    if raw is None:
        return
    try:
        man = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        refuse("%s does not parse, so the plan beside it has no source: %s" % (MANIFEST_NAME, exc))
        return
    settings = man.get("flash_settings") if isinstance(man, dict) else None
    if isinstance(settings, dict):
        for key, field in (("flash_mode", "mode"), ("flash_size", "size"), ("flash_freq", "freq")):
            word = settings.get(key)
            if isinstance(word, str) and word != doc["flash"][field]:
                refuse("%s says flash %s is %r and %s says %r: the plan and the manifest it was generated from do not "
                       "describe one build" % (PLAN_NAME, field, doc["flash"][field], MANIFEST_NAME, word))
    files = man.get("flash_files") if isinstance(man, dict) else None
    if not isinstance(files, dict) or not files:
        refuse("%s lists no flash_files, so %s names offsets nothing in this build was placed at" %
               (MANIFEST_NAME, PLAN_NAME))
    at = set()
    for key in files:
        text = str(key).strip().lower()
        try:
            at.add(int(text[2:] if text.startswith("0x") else text, 16))
        except ValueError:
            refuse("%s lists an image at %r, which is not an offset" % (MANIFEST_NAME, key))
    planned = set(value for value, _name, _size in writes)
    if planned != at:
        refuse("%s writes at %s and %s lists %s, and those are not the same places" %
               (PLAN_NAME, fmt_set(planned), MANIFEST_NAME, fmt_set(at)))


def fmt_set(values):
    return ", ".join("0x%x" % v for v in sorted(values)) or "nothing"

# --- the fixtures --self-test runs against the code above -------------------------
# Built here rather than read from testdata: a mode whose inputs a friendly hand could
# edit is a mode that stops meaning anything. One good asset, and one file per family of
# thing that must not reach a board.

FIX_IMAGES = [
    ("images/bootloader/bootloader.bin", 0x0, 20000),
    ("images/partition_table/partition-table.bin", 0x8000, 3072),
    ("images/ota_data_initial.bin", 0x11000, 8192),
    ("images/gorb-os.bin", 0x20000, 400000),
]
FIX_VERSION = "v1.8.4"
FIX_KEEP = ["nvs", "phy_init", "storage", "assets", "apps"]
FIX_FLASH = {"mode": "dio", "size": "16MB", "freq": "80m"}
FIX_MANIFEST = (json.dumps({
    "flash_settings": {"flash_mode": "dio", "flash_size": "16MB", "flash_freq": "80m"},
    "flash_files": {"0x0": "bootloader/bootloader.bin", "0x8000": "partition_table/partition-table.bin",
                    "0x11000": "ota_data_initial.bin", "0x20000": "gorb-os.bin"},
    "extra_esptool_args": {"after": "hard_reset", "before": "default_reset", "stub": True, "chip": RELEASE_CHIP},
}, indent=4) + "\n").encode()
FIX_ZEROS = bytes(17 << 20)   # one member under the per-member cap, three of them over the total


def fix_blob(size, seed):
    """Deterministic filler that begins with an ESP image magic. --check reads the plan
    and not the image format, so this is a plausible payload rather than a parsed one:
    orbpack's round trip through firmware.Load is what proves real headers, and a fixture
    that faked those too would be checking less than it looks like it checks."""
    pattern = bytes((seed * 37 + i * 11 + 5) % 256 for i in range(251))
    body = bytearray((pattern * (size // len(pattern) + 1))[:size] or b"\x00" * size)
    if body:
        body[0] = 0xE9
    return bytes(body)


def fix_doc(images):
    """The plan for the fixture images, generated the way the packer generates it, so the
    good asset is the real shape and not a fixture-shaped excuse for one."""
    entries = [{"file": name, "offset": "0x%x" % offset, "size": len(blob),
                "sha256": hashlib.sha256(blob).hexdigest()} for name, offset, blob in images]
    return {"format": 1, "version": FIX_VERSION, "chip": RELEASE_CHIP, "flash": dict(FIX_FLASH),
            "plans": {"full": {"erase": "chip", "images": entries},
                      "update": {"erase": "none", "keep": list(FIX_KEEP), "images": entries}}}


def fix_json(doc):
    return (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode()


def good_members():
    images = [(name, offset, fix_blob(size, i + 1)) for i, (name, offset, size) in enumerate(FIX_IMAGES)]
    return [(PLAN_NAME, fix_json(fix_doc(images))), (MANIFEST_NAME, FIX_MANIFEST)] + \
        [(name, blob) for name, _offset, blob in images]


def with_doc(members, mutate):
    """One hand edit to flash.json, everything else untouched: what a corrupted download
    and a hand-edited file both look like from the reader's side."""
    out = []
    for name, blob in members:
        if name == PLAN_NAME:
            doc = json.loads(blob.decode("utf-8"))
            mutate(doc)
            blob = fix_json(doc)
        out.append((name, blob))
    return out


def set_entry(index, field, value):
    def mutate(doc):
        for plan in ("full", "update"):
            doc["plans"][plan]["images"][index][field] = value
    return mutate


def flip_digest(index):
    def mutate(doc):
        for plan in ("full", "update"):
            entry = doc["plans"][plan]["images"][index]
            entry["sha256"] = entry["sha256"][:-1] + ("0" if entry["sha256"][-1] != "0" else "1")
    return mutate


def zip_bytes(members):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, blob in members:
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))   # the fixed date orbpack writes with
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, blob)
    return buf.getvalue()


def fixtures(d):
    """Writes every fixture into d and prints one TSV row per fixture for the shell:
    the name, the path, whether --check must accept or refuse it, and the phrase the
    refusal has to contain. The loop that reads this lives in the shell, so the exact
    command a release runs is the thing under test and not a function in this file."""
    rows = []
    good = good_members()

    def emit(name, members=None, blob=None, accept=False, need="-"):
        slug = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-").lower()
        path = os.path.join(d, "%02d-%s.zip" % (len(rows) + 1, slug))
        if blob is not None:
            with open(path, "wb") as fh:
                fh.write(blob)
        else:
            with open(path, "wb") as fh:
                fh.write(zip_bytes(members))
        rows.append((name, path, "accept" if accept else "refuse", need))

    emit("the good asset", good, accept=True)
    emit("a doctored digest", with_doc(good, flip_digest(3)), need="sha256")
    emit("a member the plan names and the zip does not hold",
         [m for m in good if m[0] != "images/gorb-os.bin"], need="does not hold")
    emit("format 2", with_doc(good, lambda doc: doc.__setitem__("format", 2)), need="format")
    emit("format absent", with_doc(good, lambda doc: doc.pop("format")), need="format")
    emit("format as a string", with_doc(good, lambda doc: doc.__setitem__("format", "1")), need="format")
    emit("two writes that overlap", with_doc(good, set_entry(2, "offset", "0x8800")), need="overlap")
    emit("a write past the declared size", with_doc(good, set_entry(3, "offset", "0xfe0000")), need="past the")
    emit("an offset that is bare hex", with_doc(good, set_entry(1, "offset", "1e400")), need="offset")
    emit("an offset that is minus one", with_doc(good, set_entry(1, "offset", "-1")), need="offset")
    emit("an offset that is twenty digits", with_doc(good, set_entry(1, "offset", "0x12345678901234567890")),
         need="offset")
    emit("a member path that leaves images/", good + [("../escape.bin", b"\xe9\x00\x00\x00")],
         need="outside images/")
    emit("a member named twice", good + [("images/gorb-os.bin", b"the second copy")], need="twice")
    emit("more members than a release has",
         good + [("images/filler%02d.bin" % i, b"x") for i in range(40)], need="members")
    emit("an expansion over the cap",
         good + [("images/huge%d.bin" % i, FIX_ZEROS) for i in range(3)], need="unpacks")
    emit("a zip cut short", blob=zip_bytes(good)[:64], need="cut short")
    emit("a text file", blob=b"orb-firmware: not a zip, a message\n", need="is not a zip")

    for row in rows:
        sys.stdout.write("\t".join(row) + "\n")
    return len(rows)


def main(argv):
    mode = argv[1] if len(argv) > 1 else ""
    if mode == "check":
        codes = []
        for path in argv[2:]:
            try:
                notes = check(path)
            except Refuse as exc:
                sys.stderr.write("orb-firmware.sh: %s: %s\n" % (path, exc))
                codes.append(1)
            except (OSError, zipfile.BadZipFile, UnicodeDecodeError, ValueError) as exc:
                sys.stderr.write("orb-firmware.sh: %s: cannot read the file: %s\n" % (path, exc))
                codes.append(1)
            else:
                print("orb-firmware.sh: checked %s: %s" % (path, ", ".join(notes)))
        return 1 if codes else 0
    if mode == "fixtures":
        if len(argv) < 3:
            sys.stderr.write("orb-firmware.sh: the checker needs a directory to build fixtures in\n")
            return 2
        return 0 if fixtures(argv[2]) else 2
    sys.stderr.write("orb-firmware.sh: the checker was asked for mode %r\n" % mode)
    return 2


sys.exit(main(sys.argv))
PY
}

check_files() {
  [ $# -ge 1 ] || die "--check wants a file to check"
  run_py check "$@"
}

# self_test is the mode the release workflow runs and the one a reviewer can run:
# fixtures first, then the same --check the pack step calls, one refusal family at a
# time. Nothing here writes outside the temporary directory.
self_test() {
  local dir manifest n=0
  dir=$(mktemp -d) || die "no temporary directory to build fixtures in"
  o0_tmp=$dir
  manifest=$dir/fixtures.tsv
  run_py fixtures "$dir" >"$manifest"
  [ -s "$manifest" ] || die "self-test built no fixtures"

  local name path want need out status line
  while IFS=$'\t' read -r name path want need; do
    [ -n "$name" ] || continue
    n=$((n + 1))
    out=$(run_py check "$path" 2>&1) && status=ok || status=refused
    if [ "$want" = accept ]; then
      [ "$status" = ok ] ||
        die "self-test: the good asset was refused, so --check is broken, not the fixture: $out"
      echo "self-test: $name accepted"
    else
      [ "$status" = refused ] ||
        die "self-test: $name was NOT refused: --check accepted a fixture it must not accept"
      grep -qF -- "$need" <<<"$out" ||
        die "self-test: $name was refused for the wrong reason (wanted to hear \"$need\"): $out"
      line=$(printf '%s\n' "$out" | tail -1)
      echo "self-test: $name refused with ${line#orb-firmware.sh: }"
    fi
  done <"$manifest"
  [ "$n" -ge 17 ] || die "self-test: only $n fixtures ran, and below that the families are not a full check"
  echo "orb-firmware.sh: self-test ok ($n fixtures: one good asset, every refusal around it)"
}

# pack is the whole release step: two identical packs, one file in the out directory,
# and the asset re-read by the same --check the workflow runs on the way out.
pack() {
  [ $# -ge 2 ] || die "usage: orb-firmware.sh <os version> <out dir> [<build dir>]"
  [ $# -le 3 ] || die "too many arguments: orb-firmware.sh <os version> <out dir> [<build dir>]"
  local ver=$1 out=$2 build=${3:-$repo/build}
  # The version lands in a file name, so it is matched against a grammar and not
  # sanitised: anything else is a caller that does not know which release it is
  # naming. The width matches firmware.ParseVersion, so a laptop and the hub's own
  # name helper refuse the same strings; what the helper additionally forgives, a
  # rebuild's -N, this refuses, because the -N is a fact about the hub and not about
  # the bytes in this file.
  if [[ ! $ver =~ ^v?([0-9]{1,2})\.([0-9]{1,2})\.([0-9]{1,2})$ ]]; then
    die "version \"$ver\" is not an OS version: want v<major>.<minor>.<patch>, the way version.txt writes it (v1.8.4, or 1.8.4 without the v)"
  fi
  ver=v${BASH_REMATCH[1]}.${BASH_REMATCH[2]}.${BASH_REMATCH[3]}

  # The same guard the Makefile's firmware target runs, in the same spirit: a build dir
  # with no manifest is a tree that has not been built, and packing that is how
  # yesterday's firmware gets published under today's name.
  [ -d "$build" ] ||
    die "no build directory at $build - run idf.py build first, or pass the build dir as the third argument"
  [ -f "$build/flasher_args.json" ] ||
    die "no flasher_args.json in $build - run idf.py build first, or pass the build dir as the third argument"

  local go
  go=$(command -v go 2>/dev/null || true)
  [ -n "$go" ] || go=/usr/local/go/bin/go
  [ -x "$go" ] || die "no go toolchain on PATH or at /usr/local/go/bin: packing runs go run ./cmd/orbpack"

  local tmp
  tmp=$(mktemp -d) || die "no temporary directory to pack into"
  o0_tmp=$tmp

  local first=$tmp/first.zip second=$tmp/second.zip file
  file=$out/orb-firmware-$ver.zip
  # -flashjson is the point of the call: the release file carries the plan, the
  # embedded bundle is packed by `make firmware` with the same flag, and the two are
  # the same bytes (docs/specs/o0-1-flash-json.md).
  (cd "$pkg" && GOFLAGS=${GOFLAGS:--buildvcs=false} "$go" run -tags orbpack ./cmd/orbpack -build "$build" -out "$first" -flashjson) >/dev/null
  (cd "$pkg" && GOFLAGS=${GOFLAGS:--buildvcs=false} "$go" run -tags orbpack ./cmd/orbpack -build "$build" -out "$second" -flashjson) >/dev/null

  local sha1 sha2
  sha1=$(sha256sum "$first" | cut -d' ' -f1)
  sha2=$(sha256sum "$second" | cut -d' ' -f1)
  if [ "$sha1" != "$sha2" ]; then
    echo "orb-firmware.sh: pack 1 $sha1" >&2
    echo "orb-firmware.sh: pack 2 $sha2" >&2
    die "the same build packed twice gave different sha25s: a release whose checksum moves every run does not name a file"
  fi

  # The out directory is created only now, after every refusal above: a caller that got
  # the version or the build dir wrong is left with the tree it came with.
  { [ ! -e "$out" ] || [ -d "$out" ]; } ||
    die "$out is not a directory: the second argument is where the release file goes"
  mkdir -p "$out" || die "cannot create the out directory $out"
  [ -w "$out" ] || die "cannot write into $out: the release file needs a directory it can land in"
  mv -f "$first" "$file" 2>/dev/null || die "cannot write $file"
  check_files "$file"
  echo "orb-firmware.sh: wrote $file (sha256 $(sha256sum "$file" | cut -d' ' -f1))"
}

case ${1:-} in
--check) shift; check_files "$@" ;;
--self-test) self_test ;;
-h | --help) usage ;;
-*) die "unknown mode ${1:-}: orb-firmware.sh <os version> <out dir> [<build dir>], --check <zip> or --self-test" ;;
*) pack "$@" ;;
esac
