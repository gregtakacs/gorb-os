#!/usr/bin/env python3
"""orb-runtimes.py — the release's runtimes file, on its own (orb-os-net design §12, SH1 step 1).

    orb-runtimes.py <tag> <out dir> <orb-manager binary>
    orb-runtimes.py --check <zip>...
    orb-runtimes.py --self-test

`orb-runtimes-<tag>.zip` is the editor runtimes as a release file of their own, so a gorb-os
release needs no site change: the site's release pull (R1) reads it with `src/lib/zip.ts` and
`src/lib/runtime-bundle.ts`, on the contract of docs/specs/sh1-design.md. The archive is the three
inputs `packaging/orb-web.sh` already takes from a built hub — `export-runtime`'s tree (whose
runtime.json report becomes this file's manifest), `web/runtime/_runner/`, and
`contract/editor-api.json` — laid out at the zip's root with no top folder:

    orb-runtimes.json                 the manifest
    runtime/<id>/<file>               every runtime file, as export-runtime lays out runtime/
    runner/<file>                     the migration runner, runner/migrate.js among them
    contract/editor-api.json          the hub's editor API contract

The zip is reproducible the way orb-web.sh's tarball is: members in a fixed order, one fixed date,
one mode, deflate at one level, no extra fields, no comment, written in memory. Two runs over one
tree give one sha256, so a release's sha256sums.txt names the file and not the minute it was
packed; the build proves that to itself every time, by packing twice and comparing.

`--check` applies the same rules the site applies, in this program's own sentences: the archive's
shape (plain zip, no zip64, no encryption, no symlink, stored or deflate only, no zip slip, no
duplicate name, no member that is also a folder, the size limits, the CRCs, every member inflated
and counted) and the manifest inside it (every member listed, every listed file present, sizes and
digests matching, ids and names well formed, the runner complete, the contract readable). It exists
so a bad archive fails the release job rather than the site's pull, and it never writes anything.

`--self-test` builds the good archive and every hostile shape in a temporary directory and runs
those checks against them: the refusals are the subject under test, because a check that stopped
refusing ships an archive nobody can pull.

Python 3 stdlib only: this runs on the GitHub ubuntu runner and in the worker image's system
python, neither of which has packages to spare.
"""

import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
import zlib

PROG = "orb-runtimes.py"
PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # tools/orb-manager
RUNNER_DIR = os.path.join(PKG, "web", "runtime", "_runner")
CONTRACT_FILE = os.path.join(PKG, "contract", "editor-api.json")

# The limits, the site's numbers (sh1-design.md §"The runtime zip"), gathered in one place.
MANIFEST = "orb-runtimes.json"
CONTRACT_MEMBER = "contract/editor-api.json"
MAX_ARCHIVE = 64 * 1024 * 1024
MAX_MEMBERS = 4096
MAX_MEMBER = 16 * 1024 * 1024
MAX_TOTAL = 128 * 1024 * 1024
MAX_MANIFEST = 1024 * 1024
MAX_IDS = 256
RUNTIME_ID_MAX = 64
FILE_NAME_MAX = 255
HUB_MAX = 64

FIXED_DATE = (1980, 1, 1, 0, 0, 0)
FILE_MODE = 0o100644 << 16

TAG_RE = re.compile(r"^(?:test-)?v[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z][0-9A-Za-z.-]*)?$")
NAME_RE = re.compile(r"^orb-runtimes-((?:test-)?v[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z][0-9A-Za-z.-]*)?)\.zip$")
RUNTIME_ID_RE = re.compile(r"^[a-z][a-z0-9_-]*@[0-9][0-9A-Za-z.-]*$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")

EOCD_SIG = b"PK\x05\x06"
EOCD64_SIG = b"PK\x06\x06"
EOCD64_LOC = b"PK\x06\x07"
CENTRAL_SIG = b"PK\x01\x02"
LOCAL_SIG = b"PK\x03\x04"
EOCD_BYTES = 22
CENTRAL_BYTES = 46
LOCAL_BYTES = 30
S_IFMT = 0o170000
S_IFDIR = 0o040000
S_IFREG = 0o100000
S_IFLNK = 0o120000
UNIX_HOST = 3
FLAG_ENCRYPTED = 0x0001
FLAG_STRONG = 0x0040
"""The zip's own numbers: this check parses the archive by hand, from its central directory, and
never by trusting what a local header says about the member beside it."""


class Refuse(Exception):
    """One sentence naming the member or field that made this archive not a release file."""


def die(message):
    raise Refuse(message)


def q(value):
    return json.dumps(value, ensure_ascii=True)


def sha256_hex(blob):
    return hashlib.sha256(blob).hexdigest()


def plain_relative(name):
    """True for a path a member or a manifest entry may carry: relative, no traversal, no drive
    letter, no backslash, no NUL, no empty segment. Folder entries are the caller's business."""
    if not name or "\x00" in name or "\\" in name or ":" in name:
        return False
    if name.startswith("/"):
        return False
    return all(part and part != ".." for part in name.split("/"))


# ---- writing: one reproducible pack ---------------------------------------------------------

def manifest_bytes(doc):
    """The manifest as the release writes it: indent 2, ASCII, key order fixed, one trailing
    newline. json.dumps keeps a dict's insertion order, which is the order the contract shows."""
    return (json.dumps(doc, indent=2, ensure_ascii=True) + "\n").encode("utf-8")


def zip_bytes(pairs, methods=None, attrs=None):
    """Every member with the one fixed date, the one mode, the one compression setting: members in
    the order given, no directory entries, no data descriptors. Writing each member whole through
    `writestr` into memory is what keeps sizes known before the header goes out, and zip64 with
    them. `methods` and `attrs` exist for the self-test's hostile shapes alone."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as sink:
        for name, blob in pairs:
            info = zipfile.ZipInfo(name, FIXED_DATE)
            info.compress_type = (methods or {}).get(name, zipfile.ZIP_DEFLATED)
            info.create_system = 3
            info.external_attr = (attrs or {}).get(name, FILE_MODE)
            sink.writestr(info, blob, compress_type=info.compress_type, compresslevel=9)
    return buf.getvalue()


def pack(doc, members, manifest_blob=None, with_manifest=True):
    """The release archive: orb-runtimes.json first, then the members the manifest accounts for, in
    the order the contract gives. `manifest_blob` is the self-test's way in to bytes a dict cannot
    hold (a key written twice); the build never passes one."""
    pairs = ([(MANIFEST, manifest_bytes(doc) if manifest_blob is None else manifest_blob)]
             if with_manifest else []) + list(members)
    return zip_bytes(pairs)


def ordered_doc(version, hub, runtimes, runner, contract):
    """The manifest with its keys in the contract's order (format, version, hub, runtimes, runner,
    contract; inside a runtime id, vendor, files; inside a file name, bytes, sha256)."""
    return {
        "format": 1,
        "version": version,
        "hub": hub,
        "runtimes": [{"id": r["id"], "vendor": r["vendor"],
                      "files": [{"name": f["name"], "bytes": f["bytes"], "sha256": f["sha256"]}
                                for f in r["files"]]} for r in runtimes],
        "runner": [{"name": f["name"], "bytes": f["bytes"], "sha256": f["sha256"]} for f in runner],
        "contract": contract,
    }


def member_order(doc, blobs):
    """(member, bytes) for every file the manifest lists, in the release's order: the runtime files
    by manifest id order and then name order, then the runner by name, then the contract."""
    out = []
    for entry in doc["runtimes"]:
        for name in sorted(f["name"] for f in entry["files"]):
            member = "runtime/%s/%s" % (entry["id"], name)
            out.append((member, blobs[member]))
    for name in sorted(f["name"] for f in doc["runner"]):
        out.append(("runner/" + name, blobs["runner/" + name]))
    if doc["contract"] is not None:
        out.append((CONTRACT_MEMBER, blobs[CONTRACT_MEMBER]))
    return out


# ---- reading: the archive's shape ----------------------------------------------------------

def _u16(data, at, where):
    if at < 0 or at + 2 > len(data):
        die("%s runs past the end of the zip" % where)
    return int.from_bytes(data[at:at + 2], "little")


def _u32(data, at, where):
    if at < 0 or at + 4 > len(data):
        die("%s runs past the end of the zip" % where)
    return int.from_bytes(data[at:at + 4], "little")


def zip64_in_tail(data):
    """A zip64 end record, or the locator that points at one, anywhere in the tail this check reads
    as one file: a release archive is plain zip, and the moment either record shows up the format is
    one this program does not parse. Both are read as the format writes them, so neither test is a
    byte pattern that happens to turn up inside somebody's compressed data: a zip64 end record
    carries 44 in its own size field, and a locator lives in the last hundred bytes of the file."""
    window = data[-4096:] if len(data) > 4096 else data
    at = window.find(EOCD64_SIG)
    while at >= 0:
        if window[at + 4:at + 12] == (44).to_bytes(8, "little"):
            return True
        at = window.find(EOCD64_SIG, at + 1)
    at = window.find(EOCD64_LOC)
    while at >= 0:
        if len(window) - (at + 4) <= 102:      # where a locator that means something sits
            return True
        at = window.find(EOCD64_LOC, at + 1)
    return False


def find_end_record(data):
    """The end of central directory record: the last position whose record and comment length
    together end exactly at the end of the file, since a comment can hold the signature bytes.
    Zip64 and multi-disk are formats this check does not parse, and so refusals."""
    if len(data) > MAX_ARCHIVE:
        die("the zip is %d B, over the %d B a release file may be" % (len(data), MAX_ARCHIVE))
    if zip64_in_tail(data):
        die("the zip is zip64, which this check does not parse and no release writes")
    floor = max(0, len(data) - (EOCD_BYTES + 0xFFFF))
    for at in range(len(data) - EOCD_BYTES, floor - 1, -1):
        if data[at:at + 4] != EOCD_SIG:
            continue
        if at + EOCD_BYTES + _u16(data, at + 20, "the zip's comment") != len(data):
            continue
        on_disk = _u16(data, at + 8, "the zip's end record")
        entries = _u16(data, at + 10, "the zip's end record")
        size = _u32(data, at + 12, "the zip's end record")
        offset = _u32(data, at + 16, "the zip's end record")
        if entries == 0xFFFF or size == 0xFFFFFFFF or offset == 0xFFFFFFFF or on_disk == 0xFFFF:
            die("the zip is zip64, which this check does not parse and no release writes")
        if _u16(data, at + 4, "the zip's end record") != 0 or _u16(data, at + 6, "the zip's end record") != 0 \
                or on_disk != entries:
            die("the zip spans more than one disk, which this check does not parse")
        return at, entries, size, offset
    die("that is not a zip: it has no end of central directory record")


def ancestors_of(key):
    """Every folder a name sits inside, outermost first: a/b/c gives a and a/b."""
    parts = key.split("/")
    return ["/".join(parts[:i]) for i in range(1, len(parts))]


def local_data_at(data, central_at, name, name_bytes, method, csize, local_at):
    """The local header the central record points at, and where the member's data starts. It has to
    say what the central directory says about the same member: a reader that took a local header at
    its own word would unpack a member somewhere other than where it was told it lived."""
    who = "the local header of %s" % q(name)
    if local_at < 0 or local_at + LOCAL_BYTES > central_at:
        die("the zip holds %s, recorded at an offset outside the zip" % q(name))
    if data[local_at:local_at + 4] != LOCAL_SIG:
        die("%s, whose local header is not there" % who)
    method_here = _u16(data, local_at + 8, who)
    name_len = _u16(data, local_at + 26, who)
    extra_len = _u16(data, local_at + 28, who)
    data_at = local_at + LOCAL_BYTES + name_len + extra_len
    if data_at + csize > central_at:
        die("the zip holds %s, whose data runs into the central directory" % q(name))
    if method_here != method or data[local_at + LOCAL_BYTES:data_at] != name_bytes:
        die("the zip holds %s, whose local header disagrees with the central directory" % q(name))
    return data_at


def member_payload(data, member):
    """One member's bytes: stored as they are, or inflated, against the size and CRC the central
    record declared for it. Every member is read whole, because a zip is only as safe as the data a
    reader is willing to look at."""
    name, where = member["name"], "a member"
    raw = data[member["data_at"]:member["data_at"] + member["csize"]]
    if member["method"] == 0:
        blob = raw
    else:
        try:
            step = zlib.decompressobj(-15)
            blob = step.decompress(raw, member["usize"] + 1) + step.flush()
            overrun = bool(step.unconsumed_tail)
        except zlib.error as exc:
            die("the zip holds %s, whose deflate stream does not decode: %s" % (q(name), exc))
        if overrun or len(blob) > member["usize"]:
            die("the zip holds %s, which inflates past its declared %d B" % (q(name), member["usize"]))
        if len(blob) != member["usize"]:
            die("the zip holds %s, which inflates to %d B and not its declared %d B"
                % (q(name), len(blob), member["usize"]))
    got = zlib.crc32(blob) & 0xFFFFFFFF
    if got != member["crc"]:
        die("the zip holds %s, whose bytes give CRC 0x%08x and not the 0x%08x recorded for it"
            % (q(name), got, member["crc"]))
    return blob


def read_zip(data):
    """Every file member of the archive, in central-directory order, as [(name, bytes)]. Folder
    entries are read and refused or ignored by the same rules the site's reader applies to them:
    this program writes none, and a release file that carries one says nothing extra. Every hostile
    shape the site refuses is refused here too, with this program's sentence for it."""
    end_at, entries, cd_size, cd_off = find_end_record(data)
    if entries > MAX_MEMBERS:
        die("the zip declares %d members, over the %d a release file may hold" % (entries, MAX_MEMBERS))
    if cd_off > len(data) or cd_size > len(data) - cd_off or cd_off + cd_size != end_at:
        die("the central directory its end record points at is not the one this zip ends with")

    members = []
    keys = set()
    files = set()
    folders = set()
    declared = 0
    at = cd_off
    for index in range(entries):
        where = "the zip's central record %d of %d" % (index + 1, entries)
        record_at = at
        if at + CENTRAL_BYTES > end_at:
            die("%s is missing: the central directory ends inside it" % where)
        if data[at:at + 4] != CENTRAL_SIG:
            die("%s is not a central directory record" % where)
        flags = _u16(data, at + 8, where)
        method = _u16(data, at + 10, where)
        crc = _u32(data, at + 16, where)
        csize = _u32(data, at + 20, where)
        usize = _u32(data, at + 24, where)
        name_len = _u16(data, at + 28, where)
        stop = at + CENTRAL_BYTES + name_len + _u16(data, at + 30, where) + _u16(data, at + 32, where)
        if stop > end_at:
            die("%s runs past the central directory its end record counts" % where)
        name_bytes = data[at + CENTRAL_BYTES:at + CENTRAL_BYTES + name_len]
        try:
            name = name_bytes.decode("utf-8")
        except UnicodeDecodeError:
            die("the zip holds a member whose name is not valid UTF-8")
        at = stop
        who = "the zip holds %s" % q(name)
        is_dir = name.endswith("/")
        key = name[:-1] if is_dir else name

        if flags & FLAG_ENCRYPTED:
            die("%s encrypted, which this check does not read" % who)
        if flags & FLAG_STRONG:
            die("%s strongly encrypted, which this check does not read" % who)
        if method not in (0, 8):
            die("%s, compressed with method %d, and this check reads stored and deflate only" % (who, method))
        if not plain_relative(key):
            die("%s, which is not a plain relative path" % who)
        if is_dir and (usize or csize):
            die("%s, a folder that declares %d B of data" % (who, usize))
        if _u16(data, record_at + 4, where) >> 8 == UNIX_HOST:
            kind = (_u32(data, record_at + 38, where) >> 16) & S_IFMT
            if kind == S_IFLNK:
                die("%s, a symlink, which this check does not read" % who)
            if kind not in (0, S_IFDIR if is_dir else S_IFREG):
                die("%s, which its Unix mode says is neither a plain file nor a folder" % who)
        if usize > MAX_MEMBER:
            die("%s at %d B, over the %d B one member may be" % (who, usize, MAX_MEMBER))
        declared += usize
        if declared > MAX_TOTAL:
            die("the zip declares %d B of members in all, over the %d B they may be" % (declared, MAX_TOTAL))
        if method == 0 and csize != usize:
            die("%s, stored with %d B against its declared %d B" % (who, csize, usize))
        if key in keys:
            die("the zip names %s twice" % q(key))
        for folder in ancestors_of(key):
            if folder in files:
                die("%s, filed inside %s, which this zip also holds as a file" % (who, q(folder)))
        if not is_dir and key in folders:
            die("%s, a file this zip already needs as a folder other members are in" % who)
        keys.add(key)
        if is_dir:
            folders.add(key)
        else:
            files.add(key)
        folders.update(ancestors_of(key))
        members.append({"name": name, "dir": is_dir, "method": method, "crc": crc, "csize": csize,
                        "usize": usize,
                        "data_at": local_data_at(data, cd_off, name, name_bytes, method, csize,
                                                 _u32(data, record_at + 42, where))})
    if at != end_at:
        die("the zip declares %d members and its central directory holds %d of them" % (entries, len(members)))
    return [(m["name"], member_payload(data, m)) for m in members if not m["dir"]]


# ---- reading: the manifest inside it -------------------------------------------------------

def is_int_one(value):
    """The integer 1 and nothing else: True is not 1 here, and neither is "1"."""
    return isinstance(value, int) and not isinstance(value, bool) and value == 1


def json_object_of(blob, what):
    """JSON, or the refusal: bytes that are not UTF-8, text that is not one JSON document, and an
    object that names one key twice — a duplicate key means two meanings for one field, and which
    one a reader keeps depends on which parser it happens to be."""
    def hook(pairs):
        seen = set()
        for key, _ in pairs:
            if key in seen:
                die("%s repeats the key %s, and one manifest cannot mean two things" % (what, q(key)))
            seen.add(key)
        return dict(pairs)

    try:
        text = blob.decode("utf-8")
    except UnicodeDecodeError:
        die("%s is not UTF-8 JSON" % what)
    try:
        return json.loads(text, object_pairs_hook=hook)
    except json.JSONDecodeError as exc:
        die("%s is not JSON: %s" % (what, exc))
    except RecursionError:
        die("%s is JSON nested deeper than this check reads" % what)


def object_of(value, name):
    if not isinstance(value, dict):
        die("%s is not a JSON object" % name)
    return value


def byte_count(value, member):
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        die("orb-runtimes.json says %s is %s bytes, which is not a byte count" % (member, q(value)))
    return value


def digest(value, member):
    if not isinstance(value, str) or not SHA_RE.match(value):
        die("orb-runtimes.json names %s %s, which is not a sha256" % (member, q(value)))
    return value


def entry_name(value, listed_as):
    if not isinstance(value, str) or not value or len(value) > FILE_NAME_MAX:
        die("orb-runtimes.json lists %s %s, which is not a file name" % (listed_as, q(value)))
    if value.endswith("/"):
        die("orb-runtimes.json lists %s %s, which is a folder and not a file" % (listed_as, q(value)))
    if not plain_relative(value):
        die("orb-runtimes.json lists %s %s, which is not a plain relative path" % (listed_as, q(value)))
    return value


def check_member(member, declared_bytes, declared_sha, files):
    """The member itself: there, exactly as long as the manifest says, exactly the bytes it names."""
    data = files.get(member)
    if data is None:
        die("orb-runtimes.json names %s, which is not in the zip" % member)
    if len(data) != declared_bytes:
        die("orb-runtimes.json says %s is %d B, and the zip carries %d B of it"
            % (member, declared_bytes, len(data)))
    got = sha256_hex(data)
    if got != declared_sha:
        die("orb-runtimes.json says %s is %s, and the zip's bytes give %s" % (member, declared_sha, got))
    return data


def check_entry(raw, listed_as, member, files):
    entry = object_of(raw, "orb-runtimes.json's %s entry" % listed_as)
    name = entry_name(entry.get("name"), listed_as)
    declared_bytes = byte_count(entry.get("bytes"), "%s %s" % (listed_as, q(name)))
    declared_sha = digest(entry.get("sha256"), "%s %s" % (listed_as, q(name)))
    return check_member(member, declared_bytes, declared_sha, files)


def check_runtime_entries(raw, files, listed):
    """The manifest's runtimes: the ids this release's runtime serves, each with every file it is
    made of. These entries are export-runtime's, unchanged, in the order it wrote them."""
    ids = []
    counted = 0
    for raw_entry in raw:
        entry = object_of(raw_entry, "an orb-runtimes.json runtime entry")
        rid = entry.get("id")
        if not isinstance(rid, str) or len(rid) > RUNTIME_ID_MAX or not RUNTIME_ID_RE.match(rid):
            die("orb-runtimes.json names %s, which is not a runtime id"
                % q(rid if isinstance(rid, str) else str(rid)))
        if rid in ids:
            die("orb-runtimes.json names the runtime %s twice" % rid)
        ids.append(rid)
        entries = entry.get("files")
        if not isinstance(entries, list) or not entries:
            die("orb-runtimes.json lists no files for the runtime %s" % rid)
        seen = set()
        for raw_file in entries:
            name = entry_name(object_of(raw_file, "the runtime %s's file entry" % rid).get("name"),
                              "the runtime %s" % rid)
            if name in seen:
                die("orb-runtimes.json lists %s/%s twice" % (rid, name))
            seen.add(name)
            member = "runtime/%s/%s" % (rid, name)
            check_entry(raw_file, "the runtime %s" % rid, member, files)
            listed.add(member)
            counted += 1
    return ids, counted


def check_runner_entries(raw, files, listed):
    """The runner: absent or empty is a release with no runner, and a list that carries anything has
    to carry migrate.js, because that is the file the site's migration check runs (design §6.5)."""
    if raw is None:
        return 0
    if not isinstance(raw, list):
        die("orb-runtimes.json lists a runner that is not a list of files")
    seen = set()
    counted = 0
    migrate = False
    for raw_file in raw:
        name = entry_name(object_of(raw_file, "orb-runtimes.json's runner entry").get("name"), "the runner")
        if name in seen:
            die("orb-runtimes.json lists runner/%s twice" % name)
        seen.add(name)
        member = "runner/" + name
        check_entry(raw_file, "the runner", member, files)
        listed.add(member)
        counted += 1
        migrate = migrate or name == "migrate.js"
    if not migrate:
        die("orb-runtimes.json lists a runner without runner/migrate.js")
    return counted


def check_contract(raw, files, listed):
    """The editor API contract: its bytes against the manifest's, and the shape the site replays."""
    if raw is None:
        return 0
    entry = object_of(raw, "orb-runtimes.json's contract entry")
    declared_bytes = byte_count(entry.get("bytes"), CONTRACT_MEMBER)
    declared_sha = digest(entry.get("sha256"), CONTRACT_MEMBER)
    data = check_member(CONTRACT_MEMBER, declared_bytes, declared_sha, files)
    listed.add(CONTRACT_MEMBER)
    api = object_of(json_object_of(data, CONTRACT_MEMBER), CONTRACT_MEMBER)
    if not is_int_one(api.get("format")) or not isinstance(api.get("steps"), list):
        die('%s is not an editor API contract this check can read: it needs {"format": 1, "steps": [...]}'
            % CONTRACT_MEMBER)
    return 1


def check_file(path):
    """One whole release file, checked and counted. Returns the note --check prints for it; every way
    it fails is a Refuse whose sentence names the member or field that caused it."""
    base = os.path.basename(path)
    match = NAME_RE.match(base)
    if not match or len(match.group(1)) > 64:
        die("the file is not named orb-runtimes-<tag>.zip for a release tag <tag>, and this one is %s" % base)
    tag = match.group(1)
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError as exc:
        die("the file cannot be read: %s" % exc)

    members = read_zip(data)
    files = dict(members)
    if MANIFEST not in files:
        die("orb-runtimes-%s.zip carries no %s" % (tag, MANIFEST))
    raw_manifest = files[MANIFEST]
    if len(raw_manifest) > MAX_MANIFEST:
        die("%s is %d B, over the %d B a manifest may be" % (MANIFEST, len(raw_manifest), MAX_MANIFEST))
    doc = object_of(json_object_of(raw_manifest, MANIFEST), MANIFEST)

    if not is_int_one(doc.get("format")):
        die("orb-runtimes.json is format %s; this check reads format 1" % q(doc.get("format")))
    version = doc.get("version")
    if not isinstance(version, str) or version != tag:
        die("orb-runtimes.json is version %s, not the %s the archive is named for" % (q(version), q(tag)))
    hub = doc.get("hub")
    if not isinstance(hub, str) or not hub or len(hub) > HUB_MAX:
        die("orb-runtimes.json names hub %s, which is not a version of at most %d characters"
            % (q(hub), HUB_MAX))
    raw_runtimes = doc.get("runtimes")
    if not isinstance(raw_runtimes, list) or not raw_runtimes:
        die("orb-runtimes.json lists no runtimes")
    if len(raw_runtimes) > MAX_IDS:
        die("orb-runtimes.json lists %d runtimes, over the %d one release may carry"
            % (len(raw_runtimes), MAX_IDS))

    # Unknown keys, here and inside the entries, are left alone: a later manifest adds a field this
    # check ignores rather than a release this check cannot read.
    listed = set([MANIFEST])
    ids, counted = check_runtime_entries(raw_runtimes, files, listed)
    counted += check_runner_entries(doc.get("runner"), files, listed)
    counted += check_contract(doc.get("contract"), files, listed)
    for name, _ in members:
        if name not in listed:
            die("orb-runtimes-%s.zip carries %s, which orb-runtimes.json does not list" % (tag, name))
    return "%d runtimes, %d files, %s" % (len(ids), counted, version)


# ---- building from a hub binary -------------------------------------------------------------

def walk_files(root):
    """Every regular file under root, as sorted /-separated relative names. Anything that is not a
    regular file is a refusal: an export tree is files, and a symlink in a release's staging
    directory is a build that read something other than what the tree holds."""
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            if os.path.islink(full) or not os.path.isfile(full):
                die("the export tree holds %s, which is not a regular file" % rel)
            out.append(rel)
    return sorted(out)


def read_report(export_dir):
    """runtime.json, the report export-runtime wrote about what it exported: the hub's own version
    and one entry per runtime id this binary serves. The hub's version is copied and never
    invented, because the file's whole worth is that a binary said it."""
    try:
        with open(os.path.join(export_dir, "runtime.json"), "rb") as handle:
            raw = handle.read()
    except OSError:
        die("export-runtime left no runtime.json under %s" % export_dir)
    doc = object_of(json_object_of(raw, "runtime.json"), "runtime.json")
    if not is_int_one(doc.get("format")):
        die("runtime.json is format %s, and this build reads the export report of format 1"
            % q(doc.get("format")))
    hub = doc.get("hub")
    if not isinstance(hub, str) or not hub or len(hub) > HUB_MAX:
        die("runtime.json names hub %s, which is not a version of at most %d characters" % (q(hub), HUB_MAX))
    rows = doc.get("ids")
    if not isinstance(rows, list) or not rows:
        die("runtime.json lists no runtime ids, so this build has no runtimes to pack")
    if len(rows) > MAX_IDS:
        die("runtime.json lists %d runtime ids, over the %d one release may carry" % (len(rows), MAX_IDS))
    return hub, rows


def check_export(export_dir, rows):
    """Every file the report names is in the tree, is the length and the digest it claims, and the
    tree holds nothing the report does not name: the zip is the report's tree, not whatever a build
    left lying around beside it. Returns the manifest's runtime entries and the member bytes."""
    runtimes = []
    blobs = {}
    ids = []
    listed = set(["runtime.json"])
    for row in rows:
        entry = object_of(row, "a runtime.json id entry")
        rid = entry.get("id")
        if not isinstance(rid, str) or len(rid) > RUNTIME_ID_MAX or not RUNTIME_ID_RE.match(rid):
            die("runtime.json names %s, which is not a runtime id"
                % q(rid if isinstance(rid, str) else str(rid)))
        if rid in ids:
            die("runtime.json names the runtime %s twice" % rid)
        ids.append(rid)
        vendor = entry.get("vendor")
        if not isinstance(vendor, bool):
            die("runtime.json's entry for %s has vendor %s, which is neither true nor false"
                % (rid, q(vendor)))
        rows_files = entry.get("files")
        if not isinstance(rows_files, list) or not rows_files:
            die("runtime.json lists no files for the runtime %s" % rid)
        files = []
        seen = set()
        for raw_file in rows_files:
            item = object_of(raw_file, "runtime.json's entry for %s" % rid)
            name = entry_name(item.get("name"), "runtime.json's runtime %s" % rid)
            if name in seen:
                die("runtime.json lists %s/%s twice" % (rid, name))
            seen.add(name)
            declared_bytes = byte_count(item.get("bytes"), "runtime.json's runtime %s %s" % (rid, q(name)))
            declared_sha = digest(item.get("sha256"), "runtime.json's runtime %s %s" % (rid, q(name)))
            path = os.path.join(export_dir, *(rid + "/" + name).split("/"))
            try:
                with open(path, "rb") as handle:
                    blob = handle.read()
            except OSError:
                die("runtime.json names %s/%s, which the export tree does not hold" % (rid, name))
            if len(blob) != declared_bytes:
                die("runtime.json says %s/%s is %d B, and the export tree has %d B of it"
                    % (rid, name, declared_bytes, len(blob)))
            got = sha256_hex(blob)
            if got != declared_sha:
                die("runtime.json says %s/%s is %s, and the export's bytes give %s"
                    % (rid, name, declared_sha, got))
            listed.add(rid + "/" + name)
            files.append({"name": name, "bytes": declared_bytes, "sha256": declared_sha})
            blobs["runtime/%s/%s" % (rid, name)] = blob
        runtimes.append({"id": rid, "vendor": vendor, "files": files})
    for rel in walk_files(export_dir):
        if rel not in listed:
            die("the export tree holds %s, which runtime.json does not list" % rel)
    return runtimes, blobs


def read_runner():
    """Every regular file under web/runtime/_runner/, sorted by relative name: the runner the site
    drives with --runtime runtime/. The builder refuses a runner with no migrate.js in it, because
    a release the site cannot run a migration check against is not a release."""
    if not os.path.isdir(RUNNER_DIR):
        die("no %s under %s: the runner is part of the tree this packs" % (RUNNER_DIR, PKG))
    blobs = {}
    for rel in walk_files(RUNNER_DIR):
        with open(os.path.join(RUNNER_DIR, *rel.split("/")), "rb") as handle:
            blobs["runner/" + rel] = handle.read()
    if not blobs:
        die("no runner file under %s" % RUNNER_DIR)
    if "runner/migrate.js" not in blobs:
        die("no runner/migrate.js under %s, and a release the site cannot run a migration "
            "check against is not a release" % RUNNER_DIR)
    return [{"name": rel[len("runner/"):], "bytes": len(blobs[rel]),
             "sha256": sha256_hex(blobs[rel])} for rel in sorted(blobs)], blobs


def read_contract():
    """contract/editor-api.json, the hub's own recorded answers: the site replays them, so a file
    that is not a format 1 contract with a steps list has no business in a release."""
    try:
        with open(CONTRACT_FILE, "rb") as handle:
            blob = handle.read()
    except OSError:
        die("no %s under %s: the editor API contract is part of the tree this packs"
            % (CONTRACT_FILE, PKG))
    api = object_of(json_object_of(blob, CONTRACT_MEMBER), CONTRACT_MEMBER)
    if not is_int_one(api.get("format")) or not isinstance(api.get("steps"), list):
        die('%s is not an editor API contract: it needs {"format": 1, "steps": [...]} before a release packs it'
            % CONTRACT_MEMBER)
    return ({"bytes": len(blob), "sha256": sha256_hex(blob)}, {CONTRACT_MEMBER: blob})


def check_limits(manifest_blob, pairs):
    """The limits are refused before anything is written: a release file that cannot be pulled is
    worse than one that was not built, and the numbers are cheap to add up here."""
    if len(manifest_blob) > MAX_MANIFEST:
        die("%s is %d B, over the %d B a manifest may be" % (MANIFEST, len(manifest_blob), MAX_MANIFEST))
    if 1 + len(pairs) > MAX_MEMBERS:
        die("the release would carry %d members, over the %d a release file may hold"
            % (1 + len(pairs), MAX_MEMBERS))
    total = len(manifest_blob)
    for name, blob in pairs:
        if len(blob) > MAX_MEMBER:
            die("%s is %d B, over the %d B one member may be" % (name, len(blob), MAX_MEMBER))
        total += len(blob)
        if total > MAX_TOTAL:
            die("the release unpacks to %d B, over the %d B its members may be in all" % (total, MAX_TOTAL))


def write_atomic(target, out_dir, blob):
    """The bytes through a temporary file in the same directory and one rename, so a build that
    failed part way leaves no half a zip for a release job to attach. 0644: mkstemp's 0600 is not
    what a published asset is."""
    os.makedirs(out_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".orb-runtimes-", dir=out_dir)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(blob)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, target)
    except BaseException:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


def build(tag, out_dir, binary):
    """The release's runtimes file, from one built orb-manager. Nothing outside the out dir and the
    one temporary directory is written, and the temporary directory goes on every path."""
    if not TAG_RE.match(tag) or len(tag) > 64:
        die("%s is not a release tag (vX.Y.Z, vX.Y.Z-N or test-vX.Y.Z-N)" % repr(tag))
    target = os.path.join(out_dir, "orb-runtimes-%s.zip" % tag)
    if os.path.exists(target):
        die("%s already exists: remove it to rebuild it" % target)
    if not os.path.isfile(binary) or not os.access(binary, os.X_OK):
        die("no executable orb-manager at %s \u2014 run make manager first" % binary)

    tmp = tempfile.mkdtemp(prefix="orb-runtimes-")
    try:
        export_dir = os.path.join(tmp, "runtime")
        done = subprocess.run([binary, "export-runtime", export_dir],
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        if done.returncode != 0:
            die("%s export-runtime exited %d" % (binary, done.returncode))
        hub, rows = read_report(export_dir)
        runtimes, blobs = check_export(export_dir, rows)
        runner, runner_blobs = read_runner()
        contract, contract_blobs = read_contract()
        blobs.update(runner_blobs)
        blobs.update(contract_blobs)
        doc = ordered_doc(tag, hub, runtimes, runner, contract)
        pairs = member_order(doc, blobs)
        manifest = manifest_bytes(doc)
        check_limits(manifest, pairs)

        # Twice, in memory, and compared: the release's sha256 is only worth what it names if the
        # packer that produced it has no dependence on the minute it ran.
        first, second = pack(doc, pairs), pack(doc, pairs)
        if first != second:
            die("two packs of one tree gave different bytes")
        if len(first) > MAX_ARCHIVE:
            die("the packed zip is %d B, over the %d B a release file may be" % (len(first), MAX_ARCHIVE))
        write_atomic(target, out_dir, first)
        try:
            check_file(target)
        except Refuse:
            os.unlink(target)
            raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    sys.stdout.write("%s\n" % target)
    sys.stdout.write("%s  orb-runtimes-%s.zip\n" % (sha256_hex(first), tag))


# ---- the self-test: the good file and every hostile one ------------------------------------

def central_record_at(data, name):
    """Where one member's central record starts. The shapes the self-test has to build (a method
    that is not stored or deflate, an encrypted flag, a size that lies) are shapes no writer writes
    on purpose, so they are written over the bytes by hand, at the one place the reader looks."""
    end_at, entries, _size, cd_off = find_end_record(data)
    at = cd_off
    for _ in range(entries):
        name_len = _u16(data, at + 28, "a central record")
        extra_len = _u16(data, at + 30, "a central record")
        comment_len = _u16(data, at + 32, "a central record")
        if data[at + CENTRAL_BYTES:at + CENTRAL_BYTES + name_len] == name.encode("utf-8"):
            return at
        at += CENTRAL_BYTES + name_len + extra_len + comment_len
    die("the fixture has no central record for %s" % q(name))


def poke(data, at, value, width):
    """A little-endian number written over the bytes at `at`, in a copy."""
    out = bytearray(data)
    out[at:at + width] = int(value).to_bytes(width, "little")
    return bytes(out)


def member_data_at(data, name):
    """Where a member's own bytes start, found through its central and local headers."""
    local_at = _u32(data, central_record_at(data, name) + 42, "a central record")
    name_len = _u16(data, local_at + 26, "a local header")
    extra_len = _u16(data, local_at + 28, "a local header")
    return local_at + LOCAL_BYTES + name_len + extra_len


def drop(pairs, name):
    """Removes one member from a fixture's list, in place."""
    pairs[:] = [pair for pair in pairs if pair[0] != name]


def replace(pairs, name, blob):
    """Swaps one member's bytes, in place."""
    for index, (member, _) in enumerate(pairs):
        if member == name:
            pairs[index] = (name, blob)


def synth_pair(tag="v9.9.9"):
    """(manifest, members) for the good archive, from synthetic bytes: two ids, two files each, one
    of them in a subfolder, a runner, a contract. Assembled by the same ordered_doc, member_order
    and pack a release runs, so the self-test tests the packer and not a copy of it."""
    ids = [("theme@1", True, [("fonts/a.woff2", b"WOFF2 fixture font\n"),
                             ("session.js", b"export const theme = 1;\n")]),
           ("ui@1", False, [("img/logo.svg", b"<svg xmlns='x'/>\n"),
                            ("ui.css", b".ui { color: #123456 }\n")])]
    blobs = {}
    runtimes = []
    for rid, vendor, files in ids:
        entries = []
        for name, blob in files:
            blobs["runtime/%s/%s" % (rid, name)] = blob
            entries.append({"name": name, "bytes": len(blob), "sha256": sha256_hex(blob)})
        runtimes.append({"id": rid, "vendor": vendor, "files": entries})
    runner_blob = b"// the migration runner, fixture bytes\n"
    blobs["runner/migrate.js"] = runner_blob
    runner = [{"name": "migrate.js", "bytes": len(runner_blob), "sha256": sha256_hex(runner_blob)}]
    contract_blob = b'{"format": 1, "steps": []}\n'
    blobs[CONTRACT_MEMBER] = contract_blob
    doc = ordered_doc(tag, "v9.9.9-test", runtimes, runner,
                      {"bytes": len(contract_blob), "sha256": sha256_hex(contract_blob)})
    return doc, member_order(doc, blobs)


def fixtures(root):
    """Writes every fixture into its own folder under root (the file name is part of what is under
    test, and a folder per fixture keeps one hostile name from shading another), and returns the
    table --self-test drives: (label, path, accepted or refused, the phrase the refusal must
    contain). Built with zipfile, plus byte patches where zipfile cannot write the shape."""
    rows = []

    def emit(label, blob, need="-", accept=False, name="orb-runtimes-v9.9.9.zip"):
        folder = os.path.join(root, "%02d" % (len(rows) + 1))
        os.makedirs(folder)
        path = os.path.join(folder, name)
        with open(path, "wb") as handle:
            handle.write(blob)
        rows.append((label, path, accept, need))

    def hostile(label, need, mutate, name="orb-runtimes-v9.9.9.zip"):
        """One hostile archive from the good inputs plus a mutation, written as bytes."""
        doc, members = synth_pair()
        out = mutate(doc, members)
        emit(label, out if isinstance(out, bytes) else pack(doc, members), need=need, name=name)

    def patched(label, need, mutate):
        """One hostile archive that only a byte patch can be: a shape no writer writes on purpose,
        so the good bytes are built first and written over."""
        emit(label, mutate(pack(*synth_pair())), need=need)

    emit("the good archive", pack(*synth_pair()), accept=True)

    # ---- the manifest's own lies -----------------------------------------------------------
    hostile("a member the manifest does not list", "which orb-runtimes.json does not list",
            lambda doc, members: members.append(("extra.txt", b"nobody vouched for me")))
    hostile("a member the manifest names and the zip does not carry", "which is not in the zip",
            lambda doc, members: drop(members, "runtime/theme@1/fonts/a.woff2"))
    hostile("a listed sha256 that is not the member's", "and the zip's bytes give",
            lambda doc, members: flip_digest_entry(doc["runtimes"][0]["files"][0]))
    hostile("a listed size that is not the member's", "and the zip carries",
            lambda doc, members: doc["runtimes"][0]["files"][0].__setitem__(
                "bytes", doc["runtimes"][0]["files"][0]["bytes"] + 1))
    hostile("format 2", "is format 2", lambda doc, members: doc.__setitem__("format", 2))
    hostile("format as JSON's true, which is not the number 1", "is format true",
            lambda doc, members: doc.__setitem__("format", True))
    hostile("a version that is not the file name's tag",
            'not the "v9.9.8" the archive is named for', lambda doc, members: None,
            name="orb-runtimes-v9.9.8.zip")
    hostile("a runtime id with a capital in it", "which is not a runtime id",
            lambda doc, members: doc["runtimes"][0].__setitem__("id", "Theme@1"))
    hostile("one runtime id listed twice", "names the runtime ui@1 twice",
            lambda doc, members: doc["runtimes"].append(dict(doc["runtimes"][1])))
    hostile("one file listed twice under one id", "lists ui@1/img/logo.svg twice",
            lambda doc, members: doc["runtimes"][1]["files"].append(dict(doc["runtimes"][1]["files"][0])))
    hostile("a file name that walks out of its runtime", "which is not a plain relative path",
            lambda doc, members: doc["runtimes"][0]["files"][0].__setitem__("name", "../out.js"))
    hostile("a runner listed with no migrate.js in it", "a runner without runner/migrate.js",
            lambda doc, members: no_runner(doc, members))
    hostile("a contract that is not an editor API contract", "not an editor API contract",
            lambda doc, members: wrong_contract(doc, members))
    hostile("a manifest that names one key twice", 'repeats the key "format"',
            lambda doc, members: pack(doc, members, manifest_blob=manifest_bytes(doc).decode("utf-8")
                                      .replace('"format": 1,', '"format": 1,\n  "format": 1,', 1)
                                      .encode("utf-8")))
    hostile("no manifest at all", "carries no orb-runtimes.json",
            lambda doc, members: pack(doc, members, with_manifest=False))
    hostile("a manifest over the size one may be", "over the 1048576 B a manifest may be",
            lambda doc, members: doc.__setitem__("note", "x" * (MAX_MANIFEST + 8)))
    hostile("not a zip, a message", "not a zip", lambda doc, members: b"orb-runtimes: not a zip at all\n")
    hostile("a file that is not named for a release tag", "orb-runtimes-<tag>.zip",
            lambda doc, members: None, name="orb-runtime-v9.9.9.zip")

    # ---- the archive's own shapes ----------------------------------------------------------
    hostile('a member named "../x"', 'the zip holds "../x", which is not a plain relative path',
            lambda doc, members: members.append(("../x", b"zip slip")))
    hostile('a member named "/x"', 'the zip holds "/x", which is not a plain relative path',
            lambda doc, members: members.append(("/x", b"absolute")))
    hostile("a member named with a backslash", 'the zip holds "a\\\\b", which is not a plain relative path',
            lambda doc, members: members.append(("a\\b", b"windows separator")))
    hostile("the same member twice", 'the zip names "runner/migrate.js" twice',
            lambda doc, members: members.append(("runner/migrate.js", b"the second copy")))
    hostile("a member that is also a folder of another member",
            "which this zip also holds as a file",
            lambda doc, members: (members.append(("runtime/theme@1/a", b"the file")),
                                  members.append(("runtime/theme@1/a/b", b"filed inside it"))))
    hostile("a symlink member", "a symlink, which this check does not read",
            lambda doc, members: with_manifest_of(doc, members, attrs={"runner/migrate.js": 0o120777 << 16}))
    hostile("a member over the size one may be", "over the 16777216 B one member may be",
            lambda doc, members: poke_hostile(with_manifest_of(doc, members), "runner/migrate.js", 24,
                                              MAX_MEMBER + 4))
    hostile("members that add up past the total they may be", "in all, over the 134217728 B",
            lambda doc, members: too_much(doc, members))

    # ---- what only a byte patch can write --------------------------------------------------
    hostile("a CRC that the member's bytes do not give", "CRC 0x",
            lambda doc, members: flip_a_stored_byte(doc, members))
    patched("an encrypted member", "encrypted, which this check does not read",
            lambda blob: poke(blob, central_record_at(blob, "runner/migrate.js") + 8,
                              _u16(blob, central_record_at(blob, "runner/migrate.js") + 8,
                                   "a central record") | FLAG_ENCRYPTED, 2))
    patched("a member compressed with bzip2", "compressed with method 12",
            lambda blob: poke(blob, central_record_at(blob, "runner/migrate.js") + 10, 12, 2))
    patched("two central records pointing at one local header",
            "whose local header disagrees with the central directory",
            lambda blob: poke(blob, central_record_at(blob, CONTRACT_MEMBER) + 42,
                              _u32(blob, central_record_at(blob, "runner/migrate.js") + 42,
                                   "a central record"), 4))
    patched("a zip cut short inside the central directory", "not the one this zip ends with",
            lambda blob: poke(blob, len(blob) - EOCD_BYTES + 12,
                              _u32(blob, len(blob) - EOCD_BYTES + 12, "the zip's end record") + 1, 4))
    patched("a zip64 end record and locator appended", "zip64", zip64_tail)
    return rows


def poke_hostile(blob, member, field, value):
    """Writes over one central-directory field of one member: the number zipfile cannot be asked to
    lie about, at the one place read_zip looks for it."""
    return poke(blob, central_record_at(blob, member) + field, value, 4)


def flip_digest_entry(entry):
    entry["sha256"] = entry["sha256"][:-1] + ("0" if entry["sha256"][-1] != "1" else "2")


def no_runner(doc, members):
    """A runner list that carries a file and not the migration runner."""
    drop(members, "runner/migrate.js")
    blob = b"// not the migration runner\n"
    members.append(("runner/other.js", blob))
    doc["runner"] = [{"name": "other.js", "bytes": len(blob), "sha256": sha256_hex(blob)}]


def wrong_contract(doc, members):
    """The contract member is there and its digest matches; what it says is not a contract."""
    blob = b'{"format": 2, "steps": null}\n'
    replace(members, CONTRACT_MEMBER, blob)
    doc["contract"] = {"bytes": len(blob), "sha256": sha256_hex(blob)}


def with_manifest_of(doc, members, methods=None, attrs=None):
    """zip_bytes with the manifest in front: the self-test's way to build a hostile archive that
    still carries the good manifest, so only the one shape under test is wrong."""
    return zip_bytes([(MANIFEST, manifest_bytes(doc))] + list(members), methods=methods, attrs=attrs)


def too_much(doc, members):
    """The good members plus nine fillers that each declare a megabyte under the one-member limit:
    no single member is too big, and together they are."""
    blob = with_manifest_of(doc, list(members) + [("filler%02d.bin" % i, b"x" * 64) for i in range(9)])
    for i in range(9):
        blob = poke_hostile(blob, "filler%02d.bin" % i, 24, MAX_MEMBER - 1024 * 1024)
    return blob


def flip_a_stored_byte(doc, members):
    """The good archive with its runner stored rather than deflated, and one of that member's bytes
    changed: the central directory's CRC is the only thing left to say the bytes are not the bytes."""
    blob = with_manifest_of(doc, members, methods={"runner/migrate.js": zipfile.ZIP_STORED})
    at = member_data_at(blob, "runner/migrate.js") + 3
    out = bytearray(blob)
    out[at] ^= 0xFF
    return bytes(out)


def zip64_tail(blob):
    """A zip64 end record and its locator, written where a zip64 writer writes them: in front of the
    end record, which is what makes the locator the twenty bytes before it."""
    return (blob[:-EOCD_BYTES] + EOCD64_SIG + (44).to_bytes(8, "little") + b"\x00" * 44
            + EOCD64_LOC + b"\x00" * 16 + blob[-EOCD_BYTES:])


def self_test():
    """The one run that proves the checker still checks. The good archive comes first and every
    hostile one has to be refused for the reason it was built for: a fixture that passes, or that
    is refused by an unrelated sentence, is a rule that has stopped working."""
    root = tempfile.mkdtemp(prefix="orb-runtimes-self-test-")
    bad = []
    accepted = refused = 0
    try:
        for label, path, accept, need in fixtures(root):
            try:
                note = check_file(path)
            except Refuse as exc:
                if accept:
                    bad.append("%s: the good archive was refused: %s" % (label, exc))
                elif need not in str(exc):
                    bad.append("%s: refused for the wrong reason: %s" % (label, exc))
                else:
                    refused += 1
                    sys.stdout.write("ok   refused %s\n" % label)
            except Exception as exc:        # noqa: BLE001 - a crash is not a refusal
                bad.append("%s: checking it raised %s: %s" % (label, type(exc).__name__, exc))
            else:
                if accept:
                    accepted += 1
                    sys.stdout.write("ok   accepted %s (%s)\n" % (label, note))
                else:
                    bad.append("%s: the archive was accepted: %s" % (label, note))
        for line in bad:
            sys.stdout.write("FAIL %s\n" % line)
        sys.stdout.write("self-test: %d accepted, %d refused as built\n" % (accepted, refused))
    finally:
        shutil.rmtree(root, ignore_errors=True)
    return 1 if (bad or accepted != 1 or refused < 25) else 0


# ---- the command line ------------------------------------------------------------------------

USAGE = "usage: orb-runtimes.py <tag> <out dir> <orb-manager binary>\n" \
        "       orb-runtimes.py --check <zip>...\n" \
        "       orb-runtimes.py --self-test\n"


def main(argv):
    args = argv[1:]
    if args and args[0] == "--self-test":
        if len(args) != 1:
            sys.stderr.write(USAGE)
            return 2
        return self_test()
    if args and args[0] == "--check":
        if len(args) < 2:
            sys.stderr.write(USAGE)
            return 2
        codes = []
        for path in args[1:]:
            try:
                note = check_file(path)
            except Refuse as exc:
                sys.stderr.write("%s: %s: %s\n" % (PROG, path, exc))
                codes.append(1)
            else:
                sys.stdout.write("ok   %s: %s\n" % (path, note))
        return 1 if codes else 0
    if len(args) == 3 and not args[0].startswith("-"):
        try:
            build(args[0], args[1], args[2])
        except Refuse as exc:
            sys.stderr.write("%s: %s\n" % (PROG, exc))
            return 1
        return 0
    sys.stderr.write(USAGE)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
