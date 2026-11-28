#!/usr/bin/env python3
"""Host suite for app.json's blurb (v1.9.5, owner request A7).

    python3 tools/host_sdk_blurb_test.py

`app.json` may carry `"blurb": "<one line of what the app does>"`. The SDK checks it at build
time against the site's own rule (orb-os-net src/lib/app-blurb.ts: plain text, at most 280
characters, no control or text-direction characters) and writes it into the editor region's
stamp, `orb-app.js`, beside os_min; Orb Manager's extract-editors reports it (library.go
appBlurb) and the site shows it on the app's page. This suite builds scratch apps from
tests/fixtures/pagefix, reads the region back with `zipfile`, and checks that

  * a good blurb rides the stamp and reads back exactly through both readers' patterns (the
    vendored-app reader's whole-statement match, and the runtime's migrate.js `{...};` match,
    which would stop early at a literal `};` in the text);
  * every hostile blurb is refused at build time by the sentence that says why;
  * an app with neither an editor nor a page still ships a region (v1.9.5): the stamp alone, so
    its blurb rides too;
  * app.json's icon rides the region as `orb-app-icon.png`, the file's own bytes, capped, and an
    editor may not ship a member of that name;
  * no blurb means a stamp byte-identical to the one before this change.
"""
import importlib.util
import io
import json
import os
import re
import shutil
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDK = os.path.join(ROOT, "apps", "sdk", "orbsdk.py")
FIXTURE = os.path.join(ROOT, "tests", "fixtures", "pagefix")
sys.path.insert(0, os.path.join(ROOT, "tools"))
spec = importlib.util.spec_from_file_location("orbsdk_bl", SDK)
sdk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sdk)

CHECKS = [0]
FAILS = []


def ck(cond, what):
    CHECKS[0] += 1
    if not cond:
        FAILS.append(what)
        print("FAIL:", what)


def scratch(appjson):
    d = os.path.join(tempfile.mkdtemp(prefix="blapp."), "pagefix")
    shutil.copytree(FIXTURE, d)
    p = os.path.join(d, "app.json")
    m = json.load(open(p))
    for k, v in appjson.items():
        m.pop(k) if v is None else m.update({k: v})
    json.dump(m, open(p, "w"), indent=2)
    return d


def make_png(w, h, noise=False):
    """An 8-bit RGB PNG, flat or random (random does not compress, so it is large)."""
    import random
    import struct
    import zlib
    rnd = random.Random(7)
    rows = b"".join(b"\x00" + (bytes(rnd.getrandbits(8) for _ in range(w * 3)) if noise else b"\x40\x80\xc0" * w) for _ in range(h))

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))


def refused(fn):
    """The sentence fail() raised, or None when it did not."""
    try:
        fn()
    except SystemExit as e:
        return str(e.code if e.code is not None else "")
    return None


def stamp_of(d):
    region = sdk.editor_region(d, sdk.manifest(d), "v0.1.0")
    return zipfile.ZipFile(io.BytesIO(region)).read("orb-app.js")


WHOLE = re.compile(rb"^window\.__ORB_APP = (\{.*\});\n$", re.S)      # tools/vendored_apps.py STAMP_RE
MIGRATE = re.compile(r"window\.__ORB_APP\s*=\s*(\{[\s\S]*?\})\s*;")  # runtime/_runner/migrate.js


def main():
    # ---- a good blurb rides the stamp and reads back through both patterns ----
    for text in ["Counts down 25 minutes of work, then a break.",
                 "Shows {what}; then <b>more</b> & more.",
                 "Caf\u00e9 \u2615 m\u00e9t\u00e9o, \u65e5\u672c\u8a9e too",
                 "a" * sdk.BLURB_MAX]:
        st = stamp_of(scratch({"blurb": text}))
        m = WHOLE.match(st)
        ck(m is not None and json.loads(m.group(1)).get("blurb") == text, "whole-stamp read of %r: %r" % (text[:30], st[:120]))
        mm = MIGRATE.search(st.decode())
        ck(mm is not None and json.loads(mm.group(1)).get("blurb") == text, "migrate.js read of %r" % text[:30])
        ck(all(c not in st.split(b'"blurb": ')[1].split(b'", ')[0] for c in (b"}", b";", b"<", b">", b"&")),
           "the blurb's braces, semicolons and markup characters are escaped in the stamp (%r)" % st[:120])
        ck(json.loads(m.group(1)).get("slug") == "pagefix", "the rest of the stamp is intact beside the blurb")

    # ---- no blurb: the stamp is exactly what it was before blurbs existed ----
    d0 = scratch({})
    ck(stamp_of(d0) == b'window.__ORB_APP = {"slug": "pagefix", "version": "v0.1.0"};\n',
       "no blurb leaves the stamp byte-identical (%r)" % stamp_of(d0))

    # ---- every hostile blurb is refused at build time, saying why ----
    for bad, says in [
        (7, "not 7"),
        (["a"], "not ['a']"),
        ({"text": "a"}, "not {"),
        ("", "empty"),
        ("   ", "empty"),
        (" padded", "spaces"),
        ("a" * (sdk.BLURB_MAX + 1), "281 characters"),
        ("two\nlines", "U+000A"),
        ("tab\there", "U+0009"),
        ("nul\x00", "U+0000"),
        ("esc\x1b[31m", "U+001B"),
        ("del\x7f", "U+007F"),
        ("c1\x85", "U+0085"),
        ("spoof \u202eexe.txt", "U+202E"),
        ("iso \u2066x\u2069", "U+2066"),
        ("mark \u200f", "U+200F"),
        ("sep \u2028", "U+2028"),
    ]:
        why = refused(lambda: sdk.manifest(scratch({"blurb": bad})))
        ck(why is not None and "blurb" in why and says in why, "blurb %r refused saying %r (got %r)" % (bad, says, why))

    # ---- an app with neither an editor nor a page: the stamp-only region carries it ----
    dn = scratch({"page": None, "blurb": "A fine app."})
    shutil.rmtree(os.path.join(dn, "page"))
    zn = zipfile.ZipFile(io.BytesIO(sdk.editor_region(dn, sdk.manifest(dn), "v0.1.0")))
    ck([i.filename for i in zn.infolist()] == ["orb-app.js"], "a stamp-only region (%r)" % [i.filename for i in zn.infolist()])
    ck(json.loads(WHOLE.match(zn.read("orb-app.js")).group(1)).get("blurb") == "A fine app.", "its blurb rides the stamp")

    # ---- the icon rides the region, as the file's own bytes ----
    di = scratch({"icon": "icon.png"})
    png = make_png(sdk.ICON_SIDE, sdk.ICON_SIDE)
    open(os.path.join(di, "icon.png"), "wb").write(png)
    zi = zipfile.ZipFile(io.BytesIO(sdk.editor_region(di, sdk.manifest(di), "v0.1.0")))
    names = [i.filename for i in zi.infolist()]
    ck(sdk.ICON_MEMBER in names and zi.read(sdk.ICON_MEMBER) == png, "the icon is a region member, byte for byte (%r)" % names)
    ck(zi.getinfo(sdk.ICON_MEMBER).compress_type == zipfile.ZIP_STORED, "the icon member is stored")
    ck(names.index(sdk.ICON_MEMBER) < min([names.index(n) for n in names if n.startswith("page/")] or [99]),
       "the icon sits with the stored members, before the page's")
    # a native app (no editor, no page) carries it too
    dni = scratch({"page": None, "icon": "icon.png"})
    shutil.rmtree(os.path.join(dni, "page"))
    open(os.path.join(dni, "icon.png"), "wb").write(png)
    zni = zipfile.ZipFile(io.BytesIO(sdk.editor_region(dni, sdk.manifest(dni), "v0.1.0")))
    ck([i.filename for i in zni.infolist()] == ["orb-app.js", sdk.ICON_MEMBER], "a native app's region: stamp and icon")
    # refusals: too big, the wrong size, not a PNG, and an editor shipping the member itself
    big = scratch({"icon": "icon.png"})
    open(os.path.join(big, "icon.png"), "wb").write(make_png(sdk.ICON_SIDE, sdk.ICON_SIDE, noise=True))
    why = refused(lambda: sdk.editor_region(big, sdk.manifest(big), "v0.1.0"))
    ck(why is not None and "at most %d" % sdk.ICON_PNG_MAX in why, "an icon over the cap is refused (%r)" % why)
    small = scratch({"icon": "icon.png"})
    open(os.path.join(small, "icon.png"), "wb").write(make_png(64, 64))
    why = refused(lambda: sdk.editor_region(small, sdk.manifest(small), "v0.1.0"))
    ck(why is not None and "px square" in why, "an icon of the wrong size is refused (%r)" % why)
    fake = scratch({"icon": "icon.png"})
    open(os.path.join(fake, "icon.png"), "wb").write(b"GIF89a not a png")
    why = refused(lambda: sdk.editor_region(fake, sdk.manifest(fake), "v0.1.0"))
    ck(why is not None and "not a PNG" in why, "a file that is not a PNG is refused (%r)" % why)
    ed = scratch({"icon": "icon.png"})
    open(os.path.join(ed, "icon.png"), "wb").write(png)
    os.makedirs(os.path.join(ed, "editor"))
    open(os.path.join(ed, "editor", "index.html"), "w").write("<!doctype html>\n")
    open(os.path.join(ed, "editor", sdk.ICON_MEMBER), "wb").write(png)
    json.dump({"entry": "index.html", "runtime": ["ui@1"]}, open(os.path.join(ed, "editor", "editor.json"), "w"))
    mj = json.load(open(os.path.join(ed, "app.json"))); mj["editor"] = "editor"; mj.pop("page")
    json.dump(mj, open(os.path.join(ed, "app.json"), "w"))
    shutil.rmtree(os.path.join(ed, "page"))
    why = refused(lambda: sdk.editor_region(ed, sdk.manifest(ed), "v0.1.0"))
    ck(why is not None and sdk.ICON_MEMBER in why, "an editor shipping the icon member is refused (%r)" % why)

    # ---- the shelf's source-built apps each carry one, and it passes the rule ----
    for slug in ("clock", "flights", "news"):
        m = json.load(open(os.path.join(ROOT, "apps", slug, "app.json")))
        ck(isinstance(m.get("blurb"), str) and sdk.blurb_problem(m["blurb"]) is None, "%s's app.json carries a valid blurb" % slug)

    print("%d checks, %d failed" % (CHECKS[0], len(FAILS)))
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
