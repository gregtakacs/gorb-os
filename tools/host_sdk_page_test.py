#!/usr/bin/env python3
"""Host suite for apps/sdk/orbsdk.py's page (gal5-design §3.8, gal5-4).

    python3 tools/host_sdk_page_test.py [--mutations]

`app.json` may name a page: `"page": "page/index.html"`. The SDK checks the name and the
directory it points at, walks it, and packs every file it finds into the app's editor region
as a `page/<path>` member, deflated — the orb serves a deflated member as a gzip body without
inflating anything, and refuses any other kind, so the flag, the name and the directory's own
size are all build-time business. This suite is the proof the build-time half holds: scratch
apps (copies of tests/fixtures/pagefix, altered one way each), regions read back with
`zipfile`, and every refusal judged by the sentence it gives.

The numbers are the firmware's, read out of its headers rather than restated here: a page
path is ORB_PAGE_PATH_MAX bytes of segments that orb_page_path_ok admits, a member name is
ORB_PAGE_MEMBER_MAX, and the central directory is ORB_PZ_CD_MAX — one PSRAM piece on the
device. The SDK carries its own copy of all three (a tarball has no main/ to read), and the
first checks pin the two against each other.

--mutations breaks each guarded line in a private copy of orbsdk.py and expects a check to
fail: an uncaught mutant is a rule nobody is enforcing.
"""
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import sys
import tempfile
import zipfile
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDK = os.path.join(ROOT, "apps", "sdk", "orbsdk.py")
FIXTURE = os.path.join(ROOT, "tests", "fixtures", "pagefix")
RULES_H = os.path.join(ROOT, "main", "page", "orb_page_rules.h")
ZIP_H = os.path.join(ROOT, "main", "page", "orb_page_zip.h")
for _p in (SDK, FIXTURE, RULES_H, ZIP_H):
    if not os.path.exists(_p):
        sys.exit("missing " + _p + " — the checks below have no fallback")


def header(path, name):
    """A #define's number, out of the header that owns it: `90u`, `32768u`, `(8u * 1024u *
    1024u)`. The text is the firmware's own; eval is how a spelling like `(32u * 1024u)`
    becomes a number without the suite restating it."""
    m = re.search(r"^#define\s+" + name + r"\s+(\S[^\n]*)", open(path).read(), re.M)
    if not m:
        sys.exit("%s names no %s" % (path, name))
    return int(eval(m.group(1).split("/*")[0].strip().replace("u", "")))


PATH_MAX = header(RULES_H, "ORB_PAGE_PATH_MAX")
MEMBER_MAX = header(RULES_H, "ORB_PAGE_MEMBER_MAX")
CD_MAX = header(ZIP_H, "ORB_PZ_CD_MAX")
CHECKS = [0]


def load(src_text):
    """A private copy of the SDK: the text under test, the files it reads beside itself, and
    a root with no main/ in it, so it behaves as a tarball — which is what a third-party
    developer builds against, and what must therefore work on its own."""
    d = tempfile.mkdtemp(prefix="sdkpg.")
    shutil.copytree(os.path.dirname(SDK), d, dirs_exist_ok=True)
    with open(os.path.join(d, "orbsdk.py"), "w") as f:
        f.write(src_text)
    shutil.copy(os.path.join(ROOT, "tools", "orbapp.py"), os.path.join(d, "orbapp.py"))
    spec = importlib.util.spec_from_file_location("orbsdk_pg", os.path.join(d, "orbsdk.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---- scratch apps ---------------------------------------------------------------------
# Every case starts from the fixture as it is committed and alters one thing, so the suite
# judges the app a developer actually has rather than a drawing of one.
def scratch(**alt):
    """A copy of tests/fixtures/pagefix with one thing changed:
      rm=<name>          delete a file (relative to the app)
      page={name: bytes} write files into the page directory ("" value deletes)
      appjson={k: v}     set manifest keys (v None deletes the key)
      editor=True        add a minimal standalone editor directory
      json=<str>         replace app.json's bytes outright
    """
    d = tempfile.mkdtemp(prefix="pgapp.")
    dst = os.path.join(d, "pagefix")
    shutil.copytree(FIXTURE, dst)
    b = os.path.join
    if "rm" in alt:
        p = b(dst, alt["rm"])
        shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.remove(p)
    for n, v in (alt.get("page") or {}).items():
        p = b(dst, "page", n)
        if v is None:
            os.remove(p)
            continue
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "wb").write(v)
    if alt.get("editor"):
        e = b(dst, "editor")
        os.makedirs(e)
        open(b(e, "index.html"), "w").write("<!doctype html><title>Page fixture editor</title>\n")
        open(b(e, "edit.js"), "w").write("/* the editor's own file */\n")
        json.dump({"entry": "index.html", "runtime": ["ui@1"]}, open(b(e, "editor.json"), "w"))
        mj = json.load(open(b(dst, "app.json")))
        mj["editor"] = "editor"
        json.dump(mj, open(b(dst, "app.json"), "w"), indent=2)
    if alt.get("appjson"):
        m = json.load(open(b(dst, "app.json")))
        for k, v in alt["appjson"].items():
            m.pop(k) if v is None else m.update({k: v})
        json.dump(m, open(b(dst, "app.json"), "w"), indent=2)
    if "json" in alt:
        open(b(dst, "app.json"), "w").write(alt["json"])
    return dst


def region_of(sdk, d, release="v0.1.0"):
    """The region bytes, through the SDK's one builder."""
    return sdk.editor_region(d, sdk.manifest(d), release)


def read_region(region):
    zf = zipfile.ZipFile(io.BytesIO(region))
    return zf, {i.filename: i for i in zf.infolist()}


def many(d, n, size=90):
    """Write n files into the page directory whose paths relative to it are exactly `size`
    bytes, two segments deep, so the count is the only thing about them that changes."""
    names = []
    for i in range(n):
        stem = "f%03d" % i
        rel = "long/%s%s.js" % (stem, "x" * (size - len("long/") - len(stem) - len(".js")))
        p = os.path.join(d, "page", rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(b"a" * 24)
        names.append(rel)
    return names


# ---- the device's rule, as the suite models it ----------------------------------------
SEG = re.compile(rb"^[A-Za-z0-9_-][A-Za-z0-9._-]*$")
ALLOWED = set(b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-/")


def ref_path_ok(b, segs_max=4, path_max=90):
    """§3.2's rule, independent of the SDK's: the model the SDK's copy is judged against."""
    if not b or len(b) > path_max or set(b) - ALLOWED:
        return False
    if b[:1] == b"/" or b[-1:] == b"/" or b"//" in b:
        return False
    segs = b.split(b"/")
    return len(segs) <= segs_max and all(SEG.match(s) for s in segs)


def cd_size(region):
    """The central directory's size, out of the end record — the region's last 22 bytes when
    the zip carries no comment, which is the shape both the builder and this suite insist on
    (the comment itself is checked separately, with zipfile)."""
    if region[-22:-18] != b"PK\x05\x06" or region[-2:] != b"\x00\x00":
        return -1
    return int.from_bytes(region[-10:-6], "little")


def zlib_crc(b):
    return zlib.crc32(b) & 0xFFFFFFFF


# ---- the suite -------------------------------------------------------------------------
def run(sdk, text=None):
    """Every check, on a private copy of the SDK. `text` is the same source the copy was made
    from, for the one check that needs a second copy under a different environment."""
    CHECKS[0] = 0
    fails = []

    def ck(ok, what):
        CHECKS[0] += 1
        if not ok:
            fails.append(what)

    def refused(fn, needle):
        """The refusal happened, and said the thing it has to say."""
        try:
            fn()
        except SystemExit as e:
            return needle in str(e)
        except Exception as e:                                    # noqa: BLE001
            return "crash: %s" % e                                # never a pass, and it shows why
        return False

    def say(argv):
        """One command through the CLI: what it printed, whether it stood, and its sentence.
        The capture is at file descriptor 1, because `inspect` answers by running a child."""
        buf = tempfile.TemporaryFile(mode="w+b")
        keep = os.dup(1)
        sys.stdout.flush()
        os.dup2(buf.fileno(), 1)
        rc, why = 0, ""
        try:
            rc = sdk.main(argv)
        except SystemExit as e:                   # cmd_inspect exits 0 the same way it exits 1
            rc = e.code if isinstance(e.code, int) else 1
            why = "" if rc == 0 else str(e)
        finally:
            sys.stdout.flush()
            os.dup2(keep, 1)
            os.close(keep)
        buf.seek(0)
        return buf.read().decode("utf-8", "replace"), rc, why

    # ---- the numbers, against the headers that own them (§3.2, §3.5) ----
    ck(sdk.PAGE_PATH_MAX == PATH_MAX, "the SDK's page-path cap is the header's %d, not %d"
       % (PATH_MAX, sdk.PAGE_PATH_MAX))
    ck(sdk.PAGE_MEMBER_MAX == MEMBER_MAX, "the SDK's member-name cap is the header's %d, not %d"
       % (MEMBER_MAX, sdk.PAGE_MEMBER_MAX))
    ck(sdk.PAGE_CD_MAX == CD_MAX, "the SDK's directory cap is the header's %d, not %d"
       % (CD_MAX, sdk.PAGE_CD_MAX))
    ck(sdk.PAGE_FILES_MAX == 128, "a page carries at most %d files" % sdk.PAGE_FILES_MAX)
    ck("page" in sdk.MANIFEST_KEYS, "app.json may name a page")

    # ---- the fixture as it is committed: a page and no editor ----
    d = scratch()
    m = sdk.manifest(d)
    ck(m.get("page") == "page/index.html", "the fixture's app.json names its page")
    ck(sdk.page_dir(d, m) == os.path.join(d, "page"), "the page directory is the app's own")
    names = [n for n, _ in sdk.page_members(d, m)]
    want = sorted("page/" + n for n in ("index.html", "app.js", "style.css", "img/dot.svg"))
    ck(names == want, "the fixture's members, sorted: %s" % names)
    reg = region_of(sdk, d)
    zf, info = read_region(reg)
    ck(sorted(info) == ["orb-app.js"] + names, "the region is the stamp and the page: %s"
       % sorted(info))
    ck(b"editor.json" not in info, "a page-only region carries no editor.json")
    ck(info["orb-app.js"].compress_type == zipfile.ZIP_STORED, "the stamp is stored")
    ck(zf.read("orb-app.js") == b'window.__ORB_APP = {"slug": "pagefix", "version": "v0.1.0"};\n',
       "the stamp is the text an editor's region would carry (%r)" % zf.read("orb-app.js"))
    ck(all(info[n].compress_type == zipfile.ZIP_DEFLATED for n in names),
       "every page member is deflated, which is the only kind the orb can serve")
    ck(all(info[n].date_time == (1980, 1, 1, 0, 0, 0) for n in info),
       "every member carries the region's fixed date")
    ck(all((info[n].external_attr >> 16) & 0o777 == 0o644 for n in info), "every member is 0644")
    ck(all(info[n].CRC == zlib_crc(zf.read(n)) for n in info), "every member's CRC is its bytes")
    ck(zf.comment == b"", "the region carries no comment")
    ck([i.filename for i in zf.infolist()] == ["orb-app.js"] + names,
       "names ride sorted, after the stamp: %s" % [i.filename for i in zf.infolist()])
    ck(cd_size(reg) <= CD_MAX, "the directory fits in one piece (%d B)" % cd_size(reg))
    ck(len(reg) < sdk.orbapp.EDITOR_MAX, "the region fits a region (%d B)" % len(reg))
    for n, data in sdk.page_members(d, m):
        src = os.path.join(d, "page", n[len("page/"):])
        ck(zf.read(n) == data == open(src, "rb").read(), "%s's member is the file's bytes" % n)
    ck(sdk.editor_region(d, sdk.manifest(d), "v0.1.0") == reg, "a rebuild is byte-identical")

    # ---- a page and an editor directory: the editor first, exactly as it was ----
    de = scratch(editor=True)
    re_ = region_of(sdk, de)
    zfe, infoe = read_region(re_)
    ed_first = ["editor.json", "edit.js", "index.html", "orb-app.js"]
    ck([i.filename for i in zfe.infolist()] == ed_first + [
        "page/app.js", "page/img/dot.svg", "page/index.html", "page/style.css"],
       "the editor's members ride first and stored, the page's after them deflated: %s"
       % [i.filename for i in zfe.infolist()])
    ck(all(infoe[n].compress_type == zipfile.ZIP_STORED for n in ed_first),
       "an editor's members stay stored beside a page")
    ck(all(infoe[n].compress_type == zipfile.ZIP_DEFLATED for n in infoe if n.startswith("page/")),
       "and the page's stay deflated")
    ck(zfe.read("editor.json") == b'{"entry":"index.html","runtime":["ui@1"]}',
       "editor.json is still canonical beside a page (%r)" % zfe.read("editor.json"))
    ck(zfe.read("index.html") == open(os.path.join(de, "editor", "index.html"), "rb").read(),
       "the editor's own file rides flat, as it always did")

    # ---- os_min rides either half ----
    dm = scratch(appjson={"os_min": "v1.8.3"})
    zmm = read_region(region_of(sdk, dm))[0]
    ck(b'"os_min": "v1.8.3"' in zmm.read("orb-app.js"),
       "a page-only app's stamp carries os_min (%r)" % zmm.read("orb-app.js"))
    ck(sdk.manifest(dm).get("os_min") == "v1.8.3", "os_min with a page and no editor is accepted")
    # v1.9.5: every app ships a region (the stamp at least), so os_min rides an app with neither
    dn = scratch(appjson={"page": None, "os_min": "v1.8.3"})
    zn = read_region(region_of(sdk, dn))[0]
    ck([i.filename for i in zn.infolist()] == ["orb-app.js"] and b'"os_min": "v1.8.3"' in zn.read("orb-app.js"),
       "os_min with neither an editor nor a page rides a stamp-only region (%r)" % [i.filename for i in zn.infolist()])
    ck(refused(lambda: sdk.manifest(scratch(appjson={"os_min": 7})), "os_min is a release"),
       "os_min is still a release string")

    # ---- the names the rule admits, at its edges ----
    for rel in ("a.js", "-a.js", "a..b.txt", "0", "Z", "a-b_c.d.min.css", "js/orb-page.js",
                "a/b/c/d.js", "x" * 90, "x" * 80 + "/y.js", "sub/dir/deep/file.min.js",
                "img/dot.svg", "index.HTM"):
        ck(sdk.page_path_ok(rel) == bool(ref_path_ok(rel.encode())),
           "page_path_ok(%r) agrees with §3.2's rule" % rel)
    ck(sdk.page_path_ok("x" * 90) and not sdk.page_path_ok("x" * 91),
       "%d bytes is a path, %d is not" % (PATH_MAX, PATH_MAX + 1))
    ck(sdk.page_path_ok("a/b/c/d.js") and not sdk.page_path_ok("a/b/c/d/e.js"),
       "four segments, not five")
    ck(sdk.page_path_ok("a..b") and not sdk.page_path_ok(".a") and not sdk.page_path_ok("a/.b"),
       "an interior dot is fine, a leading one is the OS's")
    for bad in ("", "a b.js", "a%2fb", "a\\b", "café.css", "a/../b", "/a", "a/", "a//b", ".",
                "..", "a/.", "~a", "a`b", "a{1}", "a=1", "a\nb"):
        ck(not sdk.page_path_ok(bad), "page_path_ok refuses %r" % bad)
    ck(not sdk.page_path_ok("é.css") and not sdk.page_path_ok("a\xff b"),
       "a name that is not bytes the orb can spell is refused, whatever the filesystem calls it")
    dn = scratch(page={"-a.js": b"a", "a..b.txt": b"b", "js/orb-page.js": b"c",
                       "x" * 88 + ".w": b"d", "a/b/c/d.js": b"e"})
    nn = [n for n, _ in sdk.page_members(dn, sdk.manifest(dn))]
    ck(nn == ["page/-a.js", "page/a..b.txt", "page/a/b/c/d.js", "page/app.js",
              "page/img/dot.svg", "page/index.html", "page/js/orb-page.js",
              "page/style.css", "page/" + "x" * 88 + ".w"],
       "the edge names ride, sorted: %s" % nn)
    ck(len(max(nn, key=len)) == PATH_MAX + len("page/") and len(max(nn, key=len)) <= MEMBER_MAX,
       "the longest name here is the device's edge: %s (%d B)" % (max(nn, key=len), len(max(nn, key=len))))

    # ---- a dotfile and a dot-directory stay home ----
    dd = scratch(page={".DS_Store": b"x", ".private/keep.js": b"y"})
    got = [n for n, _ in sdk.page_members(dd, sdk.manifest(dd))]
    ck(got == want, "the dotfile and the dot-directory are skipped, not packed and not a fault: %s"
       % got)
    ck(region_of(sdk, dd) == reg, "and the region is the fixture's, byte for byte")

    # ---- 128 files is a page ----
    d128 = scratch()
    many(d128, sdk.PAGE_FILES_MAX - 4)                    # the fixture's four, plus 124 more
    ck(len(sdk.page_members(d128, sdk.manifest(d128))) == sdk.PAGE_FILES_MAX,
       "%d files ride" % sdk.PAGE_FILES_MAX)

    # ---- refusals, each by its sentence ----
    dj = lambda v: scratch(json=json.dumps({"slug": "pagefix", "title": "Page fixture",
                                             "page": v}))
    for bad in ("page.html", "page/main.html", "../page/index.html", "Page/index.html",
                "/page/index.html", "page/index.htm", "page/sub/index.html", "",
                "page//index.html", "page/index.html/x", "index.html", "page/index.html/",
                "page/index .html", "-x/index.html",
                "1-2-3-4-5-6-7-8-9-0-1-2-3-4-5-6-7-8-9-0-1-2-3-4-5-6/index.html"):
        ck(refused(lambda b=bad: sdk.manifest(dj(b)), "page names <dir>/index.html"),
           "a page of %r is refused, and says the shape it wanted" % bad)
        ck(refused(lambda b=bad: sdk.container(dj(b)), "page names <dir>/index.html"),
           "pack refuses a page of %r the same way" % bad)
    ck(refused(lambda: sdk.manifest(dj(7)), "page names <dir>/index.html"),
       "a page that is a number is refused, not read as a string")
    ck(refused(lambda: sdk.manifest(scratch(appjson={"page": True})), "page names"),
       "a page of true is refused")
    ck(refused(lambda: sdk.manifest(dj("page/index.html ")), "page names"),
       "a trailing space in the page name is refused: it is not the name of a directory")
    ck(refused(lambda: sdk.manifest(scratch(rm="page")), "has no directory page/"),
       "a missing page directory is refused by name")
    ck(refused(lambda: sdk.manifest(dj("pagex/index.html")), "has no directory pagex/"),
       "a well-shaped name for a directory the app does not have is refused by that name")
    ck(refused(lambda: sdk.manifest(dj("a" * 33 + "/index.html")), "page names <dir>/index.html"),
       "a page directory of 33 characters is past the name the rule allows")
    ck(refused(lambda: sdk.container(scratch(rm="page")), "has no directory page/"),
       "pack refuses a missing page directory the same way")
    ck(refused(lambda: sdk.manifest(scratch(page={"index.html": None})), "not a regular file"),
       "a page directory with no index.html is refused, naming the file")
    didx = scratch(rm="page/index.html")
    os.makedirs(os.path.join(didx, "page", "index.html"))
    ck(refused(lambda: sdk.manifest(didx), "not a regular file"),
       "an index.html that is a directory is refused")
    ck(refused(lambda: sdk.manifest(scratch(appjson={"editor": "page"}, page={"index.html": b"<p>x</p>\n"})),
                "same directory"),
       "a page that is the editor directory is refused: one region, one list of files")
    dsl = scratch()
    os.symlink("index.html", os.path.join(dsl, "page", "twin.html"))
    ck(refused(lambda: sdk.page_members(dsl, sdk.manifest(dsl)), "symlink"),
       "a symlink in the page is refused, not followed")
    os.remove(os.path.join(dsl, "page", "twin.html"))
    os.makedirs(os.path.join(dsl, "up"))
    os.symlink("../page", os.path.join(dsl, "page", "link"))
    ck(refused(lambda: sdk.page_members(dsl, sdk.manifest(dsl)), "symlink"),
       "a symlinked directory in the page is refused too")
    dl = tempfile.mkdtemp(prefix="pgapp.")
    shutil.copytree(FIXTURE, os.path.join(dl, "elsewhere"))
    shutil.rmtree(os.path.join(dsl, "page"))
    os.symlink(os.path.join(dl, "elsewhere"), os.path.join(dsl, "page"))
    ck(refused(lambda: sdk.manifest(dsl), "is a symlink"),
       "a page directory that is itself a symlink is refused: it is not a directory of the app")
    ck(refused(lambda: sdk.container(dsl), "is a symlink"), "and pack refuses it before anything ships")
    for bad, why in (("a b.js", "a space"), ("a%b.js", "a per-cent sign"), ("a\\b.js", "a slash"),
                     ("caf\xe9.css", "a non-ASCII byte"), ("a\tb.js", "a tab")):
        db = scratch(page={bad: b"x"})
        ck(refused(lambda p=bad: sdk.page_members(db, sdk.manifest(db)), "not a name the orb can serve"),
           "%s is refused as a member name" % why)
    d5 = scratch(page={"a/b/c/d/e.js": b"x"})
    ck(refused(lambda: sdk.page_members(d5, sdk.manifest(d5)), "not a name the orb can serve"),
       "five segments is refused")
    d91 = scratch(page={"x" * 89 + ".w": b"x"})                  # 91 bytes of path
    ck(refused(lambda: sdk.page_members(d91, sdk.manifest(d91)), "not a name the orb can serve"),
       "a 91-byte path is refused: %d bytes is the device's cap" % PATH_MAX)
    dop = scratch(page={"orb-page.js": b"window.x=1\n"})
    ck(refused(lambda: sdk.page_members(dop, sdk.manifest(dop)),
                "the orb serves orb-page.js itself; rename the page's file"),
       "orb-page.js at the page's top is refused with the sentence the design writes")
    d129 = scratch()
    many(d129, sdk.PAGE_FILES_MAX + 1 - 4)
    ck(refused(lambda: sdk.page_members(d129, sdk.manifest(d129)), "a page carries 128"),
       "the 129th file is refused, naming the cap")

    # ---- the central directory: the cap that matters is the orb's, not the file count ----
    # 128 files of 96 bytes cannot pass 32768 B (that is 128 * 142 B of directory), so the
    # suite lifts the SDK's own file cap and packs 260 maximal names: the guard below the
    # file cap must still be the one that bites.
    dcd = scratch()
    many(dcd, 260 - 4, size=90)
    dmax = scratch()
    many(dmax, sdk.PAGE_FILES_MAX - 4, size=90)              # a maximal legal page
    ck(cd_size(region_of(sdk, dmax)) < CD_MAX,
       "128 files of the longest names still fit one piece: the file cap is not the cd guard "
       "(%d B)" % cd_size(region_of(sdk, dmax)))
    keep = sdk.PAGE_FILES_MAX
    try:
        sdk.PAGE_FILES_MAX = 300                              # the file cap is not the guard here
        ck(refused(lambda: sdk.editor_region(dcd, sdk.manifest(dcd), "v0.1.0"),
                    "too long for the orb"),
           "a page whose directory is over one PSRAM piece is refused, naming the cap")
        ck(refused(lambda: sdk.editor_region(dcd, sdk.manifest(dcd), "v0.1.0"),
                    "%d at most" % CD_MAX),
           "and the sentence quotes the number the header holds")
        ck(refused(lambda: sdk.container(dcd), "too long for the orb"),
           "pack refuses it too, before a byte of the app ships")
    finally:
        sdk.PAGE_FILES_MAX = keep

    # ---- a page that pushes the region past EDITOR_MAX ----
    dcap = scratch(page={"blob.js": os.urandom(1900 * 1024), "blob2.js": os.urandom(1900 * 1024)})
    ck(refused(lambda: sdk.editor_region(dcap, sdk.manifest(dcap), "v0.1.0"), "a region holds"),
       "a page over the region's cap is refused with its size")

    # ---- a page together with a region the tree built (the clock's case) ----
    ct = region_of(sdk, scratch(editor=True))
    dt = scratch(appjson={"editor": "clock"})
    ck(sdk.editor_dir(dt, sdk.manifest(dt)) is None, "a key that names no directory builds no region")
    ck(refused(lambda: sdk.container(dt, editor=ct), "built by the tree"),
       "a page and a tree-built region together are refused, naming the slug")
    ck(refused(lambda: sdk.container(dt, editor=ct), "pagefix"),
       "and the refusal names which app's region is the problem")
    ck(len(sdk.container(scratch(appjson={"page": None, "editor": "clock"}), editor=ct)) > 1000,
       "the same call with no page is the clock's build, and still works")

    # ---- the regression: an app with no page builds the region it always built ----
    dno = scratch(editor=True, appjson={"page": None})
    ck(sdk.page_dir(dno, sdk.manifest(dno)) is None, "no page key, no page directory")
    ck(sdk.page_members(dno, sdk.manifest(dno)) == [], "no page, no members")
    rno = region_of(sdk, dno)
    zfno, info = read_region(rno)
    ck([i.filename for i in zfno.infolist()] == ["editor.json", "edit.js", "index.html",
                                                 "orb-app.js"],
       "an editor-only app's members are the same four, in the same order: %s"
       % [i.filename for i in zfno.infolist()])
    ck(all(i.compress_type == zipfile.ZIP_STORED for i in zfno.infolist()),
       "every one of them still stored")
    ck(zfno.read("editor.json") == b'{"entry":"index.html","runtime":["ui@1"]}',
       "editor.json canonical, as before")
    ck(zfno.read("orb-app.js") == b'window.__ORB_APP = {"slug": "pagefix", "version": "v0.1.0"};\n',
       "the stamp, word for word as before (%r)" % zfno.read("orb-app.js"))
    ck(zfno.read("index.html") == open(os.path.join(dno, "editor", "index.html"), "rb").read(),
       "the editor's bytes are the file's")
    ck(cd_size(rno) < CD_MAX and zfno.comment == b"", "no comment, and the directory is one piece")
    ck(sdk.editor_region(dno, sdk.manifest(dno), "v0.1.0") == rno, "and it is deterministic")
    rn0 = sdk.editor_region(scratch(rm="page"), sdk.manifest(scratch(appjson={"page": None})), "v0.1.0")
    ck([i.filename for i in read_region(rn0)[0].infolist()] == ["orb-app.js"],
       "v1.9.5: an app with neither still ships a region, the stamp alone")

    # ---- the commands, through the CLI ----
    txt, rc, why = say(["build", scratch()])
    ck(rc == 0 and "pagefix" in txt, "orbsdk.py build of a page-only app compiles (%r, %s)"
       % (txt[:60], why[:80]))
    dbad = scratch(page={"a b.js": b"x"})
    # the region before the compile, the way `build` promises: with no compiler to reach, a
    # bad page must still be the sentence you get (gal5-4, and the editor suite's own rule)
    node0 = os.environ.get("ORB_CLANG")
    os.environ["ORB_CLANG"] = "/nonexistent/clang-1"
    try:
        nclang = load(text if text else open(SDK).read())
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                nclang.main(["build", dbad])
            got = (0, "")
        except SystemExit as e:
            got = (1, str(e))
        ck(got[0] == 1 and "not a name the orb can serve" in got[1],
           "build checks a bad page before it reaches the compiler, which is not there (%s)"
           % got[1][:90])
    finally:
        if node0 is None:
            os.environ.pop("ORB_CLANG", None)
        else:
            os.environ["ORB_CLANG"] = node0
    with tempfile.TemporaryDirectory() as td:
        txt, rc, why = say(["pack", scratch(), "-o", td])
        blob = os.path.join(td, "pagefix.orbapp")
        ck(rc == 0 and os.path.isfile(blob) and os.path.getsize(blob) > 1000,
           "pack writes the container (%r, %s)" % (txt[:60], why[:80]))
        txt, rc, why = say(["inspect", blob])
        ck(rc == 0, "inspect reads the container back (%s)" % why[:80])
        h = sdk.orbapp.read_container(blob)[0]              # the writer's own reader, CRC and all
        _zf, ip = read_region(h["editor"])
        ck(sorted(ip) == ["orb-app.js"] + names,
           "the packed container's region is the stamp and the page: %s" % sorted(ip))
        ck(all(ip[n].compress_type == zipfile.ZIP_DEFLATED for n in names),
           "and every page member rode the container deflated, which is what the orb serves")
        txt, rc, why = say(["pack", dj("page/main.html")])
        ck(rc == 1 and "page names <dir>/index.html" in why,
           "pack refuses a page name that is not one (%s)" % why[:80])
        txt, rc, why = say(["pack", dsl])
        ck(rc == 1 and "symlink" in why, "pack refuses a page with a symlink in it (%s)" % why[:80])
    return fails


# ---- the mutants ----------------------------------------------------------------------
# Each entry breaks one guarded line in a private copy of orbsdk.py; the suite has to notice.
# An uncaught mutant is a rule nothing enforces.
MUTANTS = (
    ("a page directory may be a symlink", "    if os.path.islink(d):", "    if 0:"),
    ("app.json may not name a page",
     '"editor", "shelf", "os_min", "icon", "page", "blurb"}', '"editor", "shelf", "os_min", "icon", "blurb"}'),
    ("any page value is a name", "    if not g:", "    if 0:"),
    ("a page may be its own editor",
     "    if ed is not None and os.path.realpath(d) == os.path.realpath(ed):", "    if 0:"),
    ("a page directory needs no index.html", "    if not os.path.isfile(idx):", "    if 0:"),
    ("a symlink rides", "            if os.path.islink(p):", "            if 0:"),
    ("a dotfile rides", '            if e.startswith("."):\n                continue',
     "            if 0:\n                continue"),
    ("every name is a servable name",
     '        if not page_path_ok(r) or len("page/" + r) > PAGE_MEMBER_MAX:', "        if 0:"),
    ("a path may be any length", "    if not b or len(b) > PAGE_PATH_MAX or set(b) - PAGE_CH:",
     "    if not b or set(b) - PAGE_CH:"),
    ("five segments is a path", "    return len(segs) <= PAGE_SEGS_MAX and all(",
     "    return all("),
    ("a segment may start with a dot", 're.match(rb"^[A-Za-z0-9_-][A-Za-z0-9._-]*$", s)',
     're.match(rb"^[A-Za-z0-9._-]*$", s)'),
    ("the file cap is nothing", "    if len(names) > PAGE_FILES_MAX:", "    if 0:"),
    ("the page may carry orb-page.js", '        if r == "orb-page.js":', "        if 0:"),
    ("members in walking order", "    return sorted(out)", "    return out"),
    ("the page's members are stored",
     "zf.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)",
     "zf.writestr(info, data, compress_type=zipfile.ZIP_STORED)"),
    ("the read-back demands a stored page",
     "want_ct = zipfile.ZIP_STORED if num < len(members) else zipfile.ZIP_DEFLATED",
     "want_ct = zipfile.ZIP_STORED"),
    ("the page's date is today's", "info = zipfile.ZipInfo(name, ZIP_DATE)",
     "info = zipfile.ZipInfo(name, (2026, 11, 4, 12, 0, 0))"),
    ("the directory cap is nothing", "    if cd > PAGE_CD_MAX:", "    if 0:"),
    ("the region cap is nothing", "    if len(region) > orbapp.EDITOR_MAX:", "    if 0:"),
    ("no stamp for a page-only app", 'members = [("orb-app.js", stamp_text(m, release))]',
     "members = []"),
    ("the page's members stay home", "        for name, data in pages:",
     "        for name, data in []:"),
    ("the editor's members stay home", "        for name, data in members:",
     "        for name, data in []:"),
    ("os_min rides nothing at all", '    if m.get("os_min"):\n        st["os_min"] = m["os_min"]',
     "    if 0:\n        st[\"os_min\"] = m[\"os_min\"]"),
    ("a page joins a tree-built region", "    if editor and page_dir(appdir, m):", "    if 0:"),
    ("container builds no region for a page",
     '    if not editor and not (m.get("editor") and editor_dir(appdir, m) is None):',
     "    if not editor and editor_dir(appdir, m):"),
    ("build leaves the page to the compiler",
     '        if editor_dir(d, m) or page_dir(d, m) or not m.get("editor"):',
     "        if editor_dir(d, m):"),
    ("a page names nothing in particular",
     '             "not %r" % (path, p))', '             "app.json: %r" % (path,))'),
)


def main():
    with open(SDK) as f:
        text = f.read()
    fails = run(load(text), text)
    for f in fails:
        print("FAIL " + f)
    print("sdk page: %d passed, %d failed" % (CHECKS[0] - len(fails), len(fails)))
    bad = bool(fails)
    if "--mutations" in sys.argv:
        caught = 0
        for name, a, b in MUTANTS:
            if text.count(a) != 1:
                print("MISSED  %s (the anchor appears %d times: the code moved)"
                      % (name, text.count(a)))
                bad = True
                continue
            mut = text.replace(a, b)
            try:
                got = run(load(mut), mut)
            except (SystemExit, Exception) as e:                    # noqa: BLE001
                got = ["crashed: %s" % e]                           # a check that died still bit
            if got:
                caught += 1
            else:
                print("MISSED  " + name)
                bad = True
        print("mutants caught %d/%d" % (caught, len(MUTANTS)))
    print("ALL PASS" if not bad else "FAILED")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
