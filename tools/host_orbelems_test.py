#!/usr/bin/env python3
"""host_orbelems_test.py — the element-table seam, driven on the host.

`main/art/orb_elems.c` answers the one question D32 leaves open between a parsed
element table and a draw: "give me the pixels for (class, slot) at frame N". Nothing
in the tree answered it. `orb_bundle.c` unpacks a row and knows nothing about frames;
`orb_clock3.c` projects a whole table into the clock's single legacy `clk_theme_t`
and refuses every row it cannot fit into that struct's five hand slots — which is why
a theme with an animated carriage or a complication in it is refused today rather than
drawn. This file is the proof that the seam exists, is app-neutral, and refuses in
words.

Three lines are checked, all of them on host gcc against the shipped reader's own
bytes, no board and no partition:

  1. the GOLDEN answers — one animated clock section, every frame of every element
     resolved to the plane the catalogue says it is, and every echoed field (order,
     alpha, flags, extent, pivot, degrees) traced back to the row it came from;
  2. the REFUSALS — a frame past an element's own window, a hidden row, a slot the
     theme never carried, and four forgeries that make the table and the bank disagree.
     Each must answer with its own enum AND the sentence naming its own defect; D26's
     direction is say-cannot-draw-yet, never draw wrong. The mutants replay this exact
     list, because a guard relaxed in the seat() chain often returns the same enum with
     a sentence naming the NEXT guard's defect — and a mislabelled refusal is as useless
     to support as a silent accept;
  3. the MIRRORS — the class names and flag bits this C file copies from
     `theme_schema.py` and `orb_assets.h` are re-read from both and compared, so the
     vocabulary cannot drift the way orbtheme's hand-written FORMAT-1 name ranges
     once did.

R6 is what makes the frame half of this worth a suite of its own: an animation carries
frames and NO rate, so one tick is one frame and `orb_elems_next()`'s wrap-or-clamp
answer is the whole of the timing model. A mutant that flips EF_LOOP's clamp to a wrap
changes no byte of any bundle and changes what the dial shows, which is precisely the
class of bug a field-by-field check catches and a checksum never does.

   4. the SHELF BATTERY (BF11) — every theme that ships on an SD card gets the
      same question the dial asks: does the reader answer OK for every row the
      stage's own skip rules do not skip, and does it ever refuse.  The five
      shelf themes are read from `themes/` and asked under the slug their own
      bytes name, so this is a data-driven walk of the shipped bytes rather
      than a fixture of ours.  A four-row fixture beside them holds the four
      answers the seam has to keep apart — a drawn panel, a clear label, an AUX
      picture that ships its pixels, a hidden label — and three hostile vectors
      reforge that file so the exemption's edges stay edges: a clear label's row
      claiming bytes, a non-text AUX row at a 0x0 frame, a plate row at a 0x0
      frame.  All three must stay torn.  BF11's regression direction is proven
      by --pre-fix below.

    python3 tools/host_orbelems_test.py               # golden, refusals, mirrors, battery
    python3 tools/host_orbelems_test.py --mutations    # and the C mutants
    python3 tools/host_orbelems_test.py --pre-fix      # BF11 A11.1: the pre-fix failure
    python3 tools/host_orbelems_test.py --list-shelf   # themes the battery walks
"""
import os
import re
import subprocess
import sys
import tempfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import orbbundle as ob              # noqa: E402  (the writer, the oracle)
import theme_schema as ts           # noqa: E402  (the field tables, the vocabulary)

Elems_C = os.path.join(ROOT, "main", "art", "orb_elems.c")
Elems_H = os.path.join(ROOT, "main", "art", "orb_elems.h")
Bundle_C = os.path.join(ROOT, "main", "art", "orb_bundle.c")

failures, checks = [], [0]


def check(ok, msg):
    checks[0] += 1
    if not ok:
        failures.append(msg)


def eq(got, want, what):
    check(got == want, "%s: got %r, want %r" % (what, got, want))


def contains(hay, needle, what):
    check(needle in hay, "%s: %r not in %r" % (what, needle, hay))



# ---------------------------------------------------------------------------
# the fixture: one clock section, built by the shipped writer
#
# Two plates (the panel background and the crystal), two hands, one shadow pair,
# one four-frame tourbillon carriage that the OS is told to advance, and one
# twelve-frame month bank. The sprite catalogue is the byte layout this suite
# reads back, so the expected answers below are arithmetic and not belief.
# ---------------------------------------------------------------------------

def plane(w, h, masked):
    """One plane's byte count, by the rule orb_asset_slot_bytes() prices."""
    return w * h * (3 if masked else 2)


# (name, class, slot, w, h, masked, frames, flags, order, alpha, px, py, deg)
GOLDEN = (
    ("bg",        "plate",  0,  466, 466, False, 1,  0,                0,  0,   0,   0,      0),
    ("glass",     "plate",  1,   64,  64, True,  1,  ts.EF_ALPHA,      63, 128,   0,   0,      0),
    ("hour",      "hand",   0,   40,  12, True,  1,  0,                 1,  0,  20,   6,      0),
    ("minute",    "hand",   1,   40,  12, True,  1,  ts.EF_ALPHA,       3, 200,  20,   6,      0),
    ("sh_hour",   "sprite", 0,   40,  12, True,  1,  0,                 0,  0,   0,   0,      0),
    ("carriage",  "hand",   5,   24,  24, True,  4,  ts.EF_OS_ADV | ts.EF_LOOP,
                                                                        5,  0,  12,  12,  1800),
    ("comp2",     "bank",   2,   16,  16, True, 12,  ts.EF_LOOP,        7,  0,   0,   0,      0),
)


def build(elements=None, sprites=None, art=None, slug="clock"):
    """One section's bundle, through the writer that the device's reader mirrors."""
    abi = ob.GEOM_ABI6 if slug == "clock" else ob.GEOM_ABI3   # D42: the clock is v6
    return {"slug": slug, "abi_min": abi, "abi_max": abi,
            "elements": elements if elements is not None else golden_elements(),
            "scalars": {},
            "sprites": sprites if sprites is not None else golden_sprites(),
            "art": art if art is not None else golden_art()}


def golden_planes():
    """(w, h, masked, frames) per element, in bank order: a plane per frame."""
    out = []
    for (_n, _c, _s, w, h, masked, frames, _fl, _o, _a, _px, _py, _d) in GOLDEN:
        for f in range(frames):
            out.append((w, h, masked))
    return out


def golden_sprites():
    cat, at = [], 0
    for (w, h, masked) in golden_planes():
        n = plane(w, h, masked)
        cat.append({"off": at, "size": n, "w": w, "h": h})
        at += n
    return cat


def golden_art():
    total = sum(s["size"] for s in golden_sprites())
    return bytes((i * 7 + 3) & 0xFF for i in range(total))


def frame0_of(name):
    """The catalogue row a named element's first frame sits at, by bank order."""
    at, want = 0, [n for (n, _c, _s, _w, _h, _m, _f, _fl, _o, _a, _p, _q, _d) in GOLDEN
                   ].index(name)
    for i, (name_i, _c, _s, _w, _h, _m, frames, *_rest) in enumerate(GOLDEN):
        if i == want:
            return at
        at += frames
    raise AssertionError("no golden element %r" % name)


def golden_elements():
    recs, n = [], 0
    for (name, cls, slot, w, h, masked, frames, flags, order, alpha,
         px, py, deg) in GOLDEN:
        e = ts.blank_element()
        e.update({"n": n, "class": ts.CLASS_NAMES.index(cls), "slot": slot,
                  "flags": flags, "order": order, "alpha": alpha,
                  "frame0": frame0_of(name), "n_frames": frames,
                  "x": 10 + n, "y": 20 + n, "w": w, "h": h,
                  "pivot_x": px, "pivot_y": py, "degrees": deg})
        recs.append(e)
        n += 1
    return recs


# ---------------------------------------------------------------------------
# the driver: the shipped orb_elems.c, host gcc, the writer's own bytes
#
# argv is `bundle [cls slot frame]...`, so one process answers a batch and Python
# owns every expectation. The line it prints is the whole answer record: a field a
# mutant changes is a field that stops matching, with no assertion hidden in the C.
# ---------------------------------------------------------------------------

SHIM_CRC = """#pragma once
#include <stdint.h>
#include <stddef.h>
#include <zlib.h>
static inline uint32_t esp_rom_crc32_le(uint32_t crc, const uint8_t *buf, size_t len)
{ return (uint32_t)crc32((uLong)crc, buf, (uInt)len); }
"""

HARNESS_C = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "esp_rom_crc.h"
#include "orb_bundle.h"
#include "orb_elems.h"

/* One query per three argv words, answered on one line. `why` is the LAST field and
 * is printed verbatim, because the sentences are half of what is under test: an
 * answer enum that says the right thing in a sentence that names the wrong slot would
 * be a support ticket nobody can read.
 *
 * `--sec=SLUG` as the first word reads a section other than the clock's, which is what
 * lets the same driver answer for a shelf theme (`flights`, `radar`) as for the
 * fixture's. The slug is the first thing the reader is given, so a battery that hard
 * coded "clock" would silently ask one question of the wrong table. */
int main(int argc, char **argv)
{
    const char *slug = "clock";
    int base = 1;
    if (argc > 1 && strncmp(argv[1], "--sec=", 6) == 0) { slug = argv[1] + 6; base = 2; }
    if (argc < base + 1 || ((argc - base - 1) % 3) != 0) return 2;
    FILE *fp = fopen(argv[base], "rb");
    if (!fp) return 2;
    if (fseek(fp, 0, SEEK_END) != 0) { fclose(fp); return 2; }
    long n = ftell(fp);
    rewind(fp);
    uint8_t *buf = malloc((size_t)n + 1u);
    if (!buf || fread(buf, 1, (size_t)n, fp) != (size_t)n) {
        free(buf); fclose(fp); return 2;
    }
    fclose(fp);

    orb_bundle3_hdr_t h;
    orb_bundle_t b;
    const char *why = orb_bundle3_hdr_parse((const uint32_t *)(const void *)buf, &h);
    if (!why) why = orb_bundle_parse(&h, buf, (uint32_t)n, &b);
    if (why) { printf("bundle-refuse %s\n", why); return 3; }
    const orb_bundle_sec_t *sec = orb_bundle_find(&b, slug);
    if (!sec) { printf("bundle-refuse no %s section\n", slug); return 3; }

    for (int i = base + 1; i + 2 < argc; i += 3) {
        unsigned cls  = (unsigned)strtoul(argv[i], NULL, 10);
        unsigned slot = (unsigned)strtoul(argv[i + 1], NULL, 10);
        unsigned fr   = (unsigned)strtoul(argv[i + 2], NULL, 10);
        orb_elem_t e;
        char sent[256];
        sent[0] = 0;
        orb_elems_ans_t a = orb_elems_at(sec, (uint16_t)cls, (uint16_t)slot, fr,
                                         &e, sent, sizeof sent);
        if (a != ORB_ELEMS_OK) {
            printf("q %u %u %u ans %s why %s\n", cls, slot, fr,
                   orb_elems_why(a), sent);
            continue;
        }
        printf("q %u %u %u ans ok order %u alpha %u flags %u frames %u frame0 %u "
               "x %d y %d w %u h %u pivot %d %d deg %u rad %u scale %u off %u size %u "
               "plane %ux%u masked %d os_adv %d loop %d next %u last %u\n",
               cls, slot, fr, e.order, e.alpha, e.flags, e.n_frames, e.frame0,
               e.x, e.y, e.w, e.h, e.pivot_x, e.pivot_y, e.degrees, e.radius,
               e.scale16, e.off, e.size, e.plane_w, e.plane_h, (int)e.masked,
               (int)e.os_adv, (int)e.loop,
               orb_elems_next(&e, fr), orb_elems_last_frame(&e));
    }
    return 0;
}
"""


def compile_driver(tmp, src_text=None, tag="golden", hdr_text=None):
    """Host-gcc the shipped orb_elems.c plus the reader, with the crc shim.

    `src_text` replaces the .c (that is how the mutants are built) and `hdr_text` the
    header, which is where BF11's rule lives: a mutant of the RULE is as much a
    regression as a mutant of the call, and the two are one commit apart."""
    shim = os.path.join(tmp, "shim")
    os.makedirs(shim, exist_ok=True)
    with open(os.path.join(shim, "esp_rom_crc.h"), "w") as f:
        f.write(SHIM_CRC)
    harness = os.path.join(tmp, "harness_%s.c" % tag)
    with open(harness, "w") as f:
        f.write(HARNESS_C)
    e_src = os.path.join(tmp, "orb_elems_%s.c" % tag)
    with open(e_src, "w") as f:
        f.write(src_text if src_text is not None else open(Elems_C).read())
    if hdr_text is not None:                     # a mutant header, beside the mutant .c
        with open(os.path.join(tmp, "orb_elems.h"), "w") as f:
            f.write(hdr_text)
        inc = ["-I", tmp, "-I", os.path.join(ROOT, "main", "art")]
    else:
        inc = ["-I", os.path.join(ROOT, "main", "art")]
    binp = os.path.join(tmp, "elems_%s" % tag)
    cc = subprocess.run(
        ["gcc", "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror", "-Wformat=2",
         "-I", shim, *inc,
         "-I", os.path.join(ROOT, "main", "audio"),   # orb_adpcm.h
         "-o", binp, e_src, Bundle_C, harness, "-lz"],
        capture_output=True, text=True)
    if cc.returncode != 0:
        raise RuntimeError("gcc failed for %s:\n%s" % (tag, cc.stderr))
    return binp


def write_bundle(tmp, sections, tag):
    p = os.path.join(tmp, "%s.orbtheme" % tag)
    ob.write_bundle(p, "orbelems fixture", sections, serial=1)
    return p


def ask(binp, path, queries, sec=None):
    """Run the driver over a batch of (cls, slot, frame); returns the lines.

    `sec` names the section to read (BF11's shelf battery asks each theme's own slug);
    left out, it is the fixture's clock, which is what every vector here is."""
    argv = [binp]
    if sec:
        argv.append("--sec=" + sec)
    argv.append(path)
    for (c, s, f) in queries:
        argv += [str(c), str(s), str(f)]
    r = subprocess.run(argv, capture_output=True, text=True)
    return r.stdout.rstrip("\n").split("\n") if r.stdout.strip() else []


def parse(line):
    """`q C S F ans ok k v ...` / `q C S F ans <why-word> why <sentence>` -> dict."""
    w = line.split()
    assert w and w[0] == "q", line
    d = {"cls": int(w[1]), "slot": int(w[2]), "frame": int(w[3]), "ans": w[5]}
    if d["ans"] != "ok":
        d["why"] = " ".join(w[7:])
        return d
    i, kv = 6, {}
    while i < len(w):
        if w[i] == "pivot":
            kv["pivot_x"], kv["pivot_y"] = int(w[i + 1]), int(w[i + 2]); i += 3
        elif w[i] == "plane":
            a = w[i + 1].split("x")
            kv["plane_w"], kv["plane_h"] = int(a[0]), int(a[1]); i += 2
        else:
            kv[w[i]] = int(w[i + 1]); i += 2
    d["fields"] = kv
    return d


# ---------------------------------------------------------------------------
# the vectors
# ---------------------------------------------------------------------------

# Every golden element at frame 0, plus every frame of the two animated rows. The
# carriage's four frames and the month bank's twelve are the point of the file: a
# projection that can only ever answer frame 0 is what orb_clock3.c does today.
def golden_queries():
    q = []
    for (name, cls, slot, _w, _h, _m, frames, *_r) in GOLDEN:
        for f in range(frames):
            q.append((ts.CLASS_NAMES.index(cls), slot, f))
    return q


def expect(name, frame):
    """The answer record the fixture promises for (name, frame)."""
    for (n, cls, slot, w, h, masked, frames, flags, order, alpha,
         px, py, deg) in GOLDEN:
        if n != name:
            continue
        rows = golden_sprites()
        sp = rows[frame0_of(name) + frame]
        return {
            "order": order,
            "alpha": (alpha if (flags & ts.EF_ALPHA) else 255),
            "flags": flags, "frames": frames, "frame0": frame0_of(name),
            "x": 10 + GOLDEN.index((n, cls, slot, w, h, masked, frames, flags,
                                    order, alpha, px, py, deg)),
            "y": 20 + GOLDEN.index((n, cls, slot, w, h, masked, frames, flags,
                                    order, alpha, px, py, deg)),
            "w": w, "h": h, "pivot_x": px, "pivot_y": py, "deg": deg,
            "rad": 0, "scale": 0,
            "off": sp["off"], "size": sp["size"],
            "plane_w": sp["w"], "plane_h": sp["h"],
            "masked": 1 if masked else 0,
            "os_adv": 1 if (flags & ts.EF_OS_ADV) else 0,
            "loop": 1 if (flags & ts.EF_LOOP) else 0,
            "next": ((frame + 1) if (frame + 1) < frames else
                     (0 if (flags & ts.EF_LOOP) else frames - 1)),
            "last": frames - 1,
        }
    raise AssertionError("no golden element %r" % name)


def golden_checks(binp, path):
    lines = ask(binp, path, golden_queries())
    eq(len(lines), len(golden_queries()), "golden answers for every frame of every row")
    got = {}
    for ln in lines:
        d = parse(ln)
        eq(d["ans"], "ok", "frame %u of (class %u, slot %u) resolves" %
           (d["frame"], d["cls"], d["slot"]))
        got[(d["cls"], d["slot"], d["frame"])] = d["fields"]
    for (name, cls, slot, *_r) in GOLDEN:
        c = ts.CLASS_NAMES.index(cls)
        nframes = GOLDEN[[g[0] for g in GOLDEN].index(name)][6]
        for f in range(nframes):
            w, g = expect(name, f), got.get((c, slot, f))
            if g is None:
                check(False, "no answer for %s frame %d" % (name, f))
                continue
            for k in sorted(w):
                eq(g.get(k), w[k], "%s frame %d .%s" % (name, f, k))


# ---------------------------------------------------------------------------
# refusals: each forgery must answer with its own word, naming its own slot
# ---------------------------------------------------------------------------

W_HDR_CRC_W = 28                       # orbtheme.W_HDR_CRC: hdr_crc's word index in the header


SPR_BYTES = 24   # the clock's v6 catalogue row: off, size, w, h, diffx, diffy (D42)


def derived_stride(buf, geom_off, blob_off):
    """The element row width the blob itself carries (§23.5): its length less
    the fixed head, scalars, sprite catalogue and padded slug, over its own row
    count. orb_bundle.c's blob_check derives the same number; the forger uses it
    so a row is landed on the way the reader will, not the way the writer meant."""
    import struct as st
    base = geom_off + blob_off
    n_elem, n_spr, n_scal, n_slug = st.unpack_from("<4I", buf, base)
    fixed = (4 + n_scal) * 4 + n_spr * SPR_BYTES + n_slug + (-n_slug % 4)
    geom_size = st.unpack_from("<I", buf, geom_off + 8 + 16)[0]      # IDX_GEOM_SIZE
    if not n_elem:
        return ts.ELEMENT_WORDS
    return (geom_size - fixed) // (n_elem * 4)


def elem_word(buf, row, word):
    """The byte offset of one element row's word inside a written bundle.

    The blob head is the writer's four count words plus the 26 carried scalars
    (orbbundle.pack_blob), and the element rows follow it at the writer's own
    stride — theme_schema.ELEMENT_WORDS, 19 now that D32's ruling A appended
    kind and src. The stride is read from the golden walk the writer took, the
    same one `orb_bundle.c`'s blob_check() derives, which is the point: a
    forger that found the row by a different route would be testing its own
    arithmetic.
    """
    import struct as st
    from orbtheme import W_GEOM_OFF
    geom_off = st.unpack_from("<I", buf, 4 * W_GEOM_OFF)[0]
    blob_off = st.unpack_from("<I", buf, geom_off + 8 + 12)[0]     # IDX_GEOM_OFF
    stride = derived_stride(buf, geom_off, blob_off)
    return geom_off + blob_off + (4 + 26) * 4 + row * stride * 4 + word * 4


def spr_word(buf, row, word):
    """The byte offset of one sprite-catalogue row's word: the catalogue follows the
    element rows, six words each on the clock's v6 stamp, exactly as orb_bundle.c's
    blob_check() walks it."""
    import struct as st
    from orbtheme import W_GEOM_OFF
    geom_off = st.unpack_from("<I", buf, 4 * W_GEOM_OFF)[0]
    blob_off = st.unpack_from("<I", buf, geom_off + 8 + 12)[0]
    head = geom_off + blob_off + (4 + 26) * 4
    n_elem = st.unpack_from("<I", buf, geom_off + blob_off)[0]
    return head + n_elem * derived_stride(buf, geom_off, blob_off) * 4 + row * SPR_BYTES + word * 4


def regeom(buf):
    """Restamp every checksum a byte edit broke, innermost first — the discipline
    host_clock3_test.py records: restamp one and the file dies at the wrong gate."""
    import struct as st
    from orbtheme import W_GEOM_OFF, W_GEOM_SIZE, W_GEOM_CRC, W_HDR_CRC, W_SCR_W
    geom_off = st.unpack_from("<I", buf, 4 * W_GEOM_OFF)[0]
    geom_size = st.unpack_from("<I", buf, 4 * W_GEOM_SIZE)[0]
    nsec = st.unpack_from("<I", buf, 4 * W_SCR_W)[0]      # FORMAT 3: n_sections rides
    #                                                         scr_w's word (orbbundle)
    for i in range(nsec):
        rec = geom_off + 8 + i * 40
        b_off = st.unpack_from("<I", buf, rec + 12)[0]
        b_size = st.unpack_from("<I", buf, rec + 16)[0]
        st.pack_into("<I", buf, rec + 20,
                     zlib.crc32(bytes(buf[geom_off + b_off:
                                        geom_off + b_off + b_size])) & 0xFFFFFFFF)
    crc = zlib.crc32(bytes(buf[geom_off:geom_off + geom_size])) & 0xFFFFFFFF
    st.pack_into("<I", buf, 4 * W_GEOM_CRC, crc)
    st.pack_into("<I", buf, 4 * W_HDR_CRC, 0)
    return zlib.crc32(bytes(buf[:128])) & 0xFFFFFFFF


def forge_words(tmp, tag, edits, sections=None):
    """A written file with several words rewritten and every checksum restamped.

    `edits` is (where, row, word, value) tuples — `forge_file` is the one-word case. A
    hostile that empties a catalogue row has to move its size and its two extents
    together, or the resolver refuses it for the wrong reason and the vector proves
    nothing about the rule it names."""
    import struct as st
    p = write_bundle(tmp, sections if sections is not None else [build()], tag)
    buf = bytearray(open(p, "rb").read())
    for (where, row, word, value) in edits:
        at = elem_word(buf, row, word) if where == "elem" else spr_word(buf, row, word)
        buf[at:at + 4] = st.pack("<I", value & 0xFFFFFFFF)
    st.pack_into("<I", buf, 4 * W_HDR_CRC_W, regeom(buf))
    fp = os.path.join(tmp, "%s.forged.orbtheme" % tag)
    open(fp, "wb").write(bytes(buf))
    return fp


def forge_file(tmp, tag, where, row, word, value, sections=None):
    """The golden file with ONE word rewritten and the header/geom crcs restamped, so
    `orb_bundle` still accepts it and only the element resolver is left to notice. A
    forgery that orb_bundle itself rejects would test orb_bundle, not this seam.
    """
    return forge_words(tmp, tag, [(where, row, word, value)], sections)


def refusal_vectors(tmp, path):
    """Every query that must come back REFUSED, on the file that provokes it, and the
    words its refusal sentence has to name. Three ride the golden bundle (a slot that
    was declared but never carried, a frame past a real animation, a switched-off row)
    and four ride a forged one. The same list checks the shipped build's sentences AND
    every mutant, so a guard relaxed in the C cannot answer ok on a bad file.
    """
    HAND, BANK = ts.CLASS_NAMES.index("hand"), ts.CLASS_NAMES.index("bank")
    off = golden_elements()
    off[2]["flags"] = ts.EF_HIDDEN
    p_off = write_bundle(tmp, [build(elements=off)], "hidden")
    return (
        (path,     (HAND, 4, 0),  "no-such-slot",
         ("hand", "slot 4"), "a clean file refuses a declared, uncarried slot"),
        (path,     (BANK, 2, 12), "frame-past-the-animation",
         ("bank", "slot 2"), "a clean file refuses a frame past the animation's end"),
        (p_off,    (HAND, 0, 0),  "slot-carried-empty",
         ("off",), "an EF_HIDDEN row is carried-empty, not absent"),
        # The carriage (element row 5): word 6 frame0, 7 n_frames, 10 w, 11 h. Each
        # forgery has to earn the sentence naming its own defect — an answer enum with
        # a blank sentence behind it is a support ticket nobody can read.
        (forge_file(tmp, "extent-lie", "elem", 5, 10, 999),
         (HAND, 5, 0),  "table-and-catalogue-disagree",
         ("hand", "slot 5", "999"), "an element whose w lies about its plane"),
        (forge_file(tmp, "window-off-the-end", "elem", 5, 6, 9999),
         (HAND, 5, 0),  "table-and-catalogue-disagree",
         ("hand", "slot 5", "catalogue"), "a frame window that runs off the bank"),
        (forge_file(tmp, "window-past-bank", "elem", 5, 7, 4095),
         (HAND, 5, 8),  "table-and-catalogue-disagree",
         ("hand", "slot 5"), "n_frames that overruns the whole catalogue"),
        # The month bank's first plane (catalogue row 9): size word neither an opaque
        # nor a masked plate, the one refusal that says "not a plane this build draws".
        (forge_file(tmp, "size-lie", "spr", 9, 1, 13),
         (BANK, 2, 0),  "table-and-catalogue-disagree",
         ("bank row 9", "bank", "slot 2", "neither"), "a bank row whose size lies"),
    )


# ---------------------------------------------------------------------------
# the mirrors: the vocabulary this C file copies is re-read from both authorities
# ---------------------------------------------------------------------------

def mirror_checks():
    src = open(Elems_C).read()
    hdr = open(os.path.join(ROOT, "main", "art", "orb_elems.h")).read()

    # The bound is read, not assumed: the day the vocabulary grows the mirror's own
    # size is part of what must agree, and a literal 8 here would have made D34's
    # append look like a broken mirror rather than a wider one.
    names = re.search(r"CLS_NAME\[(\d+)\] = \{(.*?)\};", src, re.S)
    check(names is not None, "orb_elems.c still carries its CLS_NAME mirror")
    if names:
        eq(int(names.group(1)), len(ts.CLASS_NAMES),
           "orb_elems.c's CLS_NAME is sized to theme_schema.CLASS_NAMES")
        eq(re.findall(r'"([^"]+)"', names.group(2)), list(ts.CLASS_NAMES),
           "orb_elems.c's class names are theme_schema.CLASS_NAMES, in order")

    for cname, cval in (("EF_ALPHA", ts.EF_ALPHA), ("EF_LOOP", ts.EF_LOOP),
                        ("EF_OS_ADV", ts.EF_OS_ADV), ("EF_HIDDEN", ts.EF_HIDDEN)):
        m = re.search(r"#define\s+%s\s+0x([0-9A-Fa-f]+)u" % cname, src)
        check(m is not None, "orb_elems.c still defines %s" % cname)
        if m:
            eq(int(m.group(1), 16), cval,
               "orb_elems.c's %s is theme_schema's value" % cname)

    # The class ids, against the enum the app ABI freezes. orb_assets.h owns the
    # order; a re-numbered enum has to move this file's defines in the same commit,
    # which is the failure this half of the lint exists to make loud.
    aw = open(os.path.join(ROOT, "main", "assets", "orb_assets.h")).read()
    body = re.search(r"typedef enum \{(.*?)\} orb_asset_class_t;", aw, re.S).group(1)
    seen = 0
    for word, explicit in re.findall(r"ORB_ASSET_(\w+)(?:\s*=\s*(\d))?\s*,", body):
        if word == "CLASS_N":
            break
        if explicit:
            seen = int(explicit)
        m = re.search(r"#define\s+CLS_%s\s+(\d+)" % word.upper(), src) \
            or re.search(r"#define\s+ORB_ELEMS_CLS_%s\s+(\d+)u" % word.upper(), hdr)
        if m:
            eq(int(m.group(1)), seen,
               "%s's CLS_%s is orb_assets.h's enum position %d"
               % ("orb_elems.c" if m.string is src else "orb_elems.h", word, seen))
        seen += 1

    for call in ("orb_elems_at", "orb_elems_next", "orb_elems_last_frame",
                 "orb_elems_why"):
        check(call in hdr, "the header still promises %s()" % call)

    # BF11: the clear-label rule is ONE rule, in the header, that every reader of a
    # table calls. Its two ids are the ones theme_schema and clk_types.h own, and the
    # door's own checker is run on the shape, so the theme writer and the firmware
    # cannot stop agreeing about what an empty panel is.
    hdr_aux = re.search(r"#define\s+ORB_ELEMS_CLS_AUX\s+(\d+)u", hdr)
    hdr_txt = re.search(r"#define\s+ORB_ELEMS_AUX_TEXT\s+(\d+)u", hdr)
    check(hdr_aux is not None and hdr_txt is not None,
          "orb_elems.h still defines the clear-label rule's two ids")
    if hdr_aux:
        eq(int(hdr_aux.group(1)), ts.CLASS_AUX, "the rule's AUX class is theme_schema's")
    if hdr_txt:
        eq(int(hdr_txt.group(1)), ts.SHAPE_TEXT, "the rule's text kind is theme_schema's")
        ct = open(os.path.join(ROOT, "main", "art", "clk_types.h")).read()
        m = re.search(r"CLK_SHAPE_TEXT\s*=\s*(\d+)", ct)
        check(m is not None, "clk_types.h still carries CLK_SHAPE_TEXT")
        if m:
            eq(int(hdr_txt.group(1)), int(m.group(1)),
               "the rule's text kind is clk_types.h's CLK_SHAPE_TEXT")
    check("ORB_ELEMS_CLEAR_LABEL" in src,
          "orb_elems.c's seat() consults the shared rule (BF11)")
    for p in (os.path.join(ROOT, "main", "stage", "orb_stage.c"),
              os.path.join(ROOT, "main", "art", "orb_clock3.c")):
        check("orb_elems_clear_label" in open(p).read(),
              "%s calls the same rule rather than restating it (BF11)"
              % os.path.relpath(p, ROOT))
    check("sp.w != e->w || sp.h != e->h" not in
          open(os.path.join(ROOT, "main", "art", "orb_clock3.c")).read(),
          "orb_clock3.c's walk no longer hand-rolls the extent comparison it exempts")
    panel = {"w": 240, "h": 23, "class": ts.CLASS_AUX, "kind": ts.SHAPE_TEXT,
             "slot": 20, "n_frames": 1, "flags": 0, "radius": 0, "str": 0}
    check(ts.check_label_panel(panel, (0, 0, 0, 0)) is True,
          "theme_schema's own door calls a 0x0 in 0 B label panel clear (BF11)")
    try:
        ts.check_label_panel(panel, (0, 12, 0, 0))
        check(False, "theme_schema accepts a label panel of 0x0 in 12 B, which the "
                     "reader refuses as a torn plane")
    except ValueError:
        check(True, "the door and the reader both refuse a label frame with no extent "
                    "and a byte count in it")


def row_differs(fields, want):
    return any(fields.get(k) != v for k, v in want.items())


def name_for(cls, slot):
    """Which golden row a driver line came back for."""
    for (n, c, s, *_r) in GOLDEN:
        if c == ts.CLASS_NAMES[cls] and s == slot:
            return n
    return "?"



# ---------------------------------------------------------------------------
# the shelf battery (BF11): the shipped themes, asked the dial's question
# ---------------------------------------------------------------------------

THEMES_DIR = os.path.join(ROOT, "tools", "orb-manager", "themes")

# The stage's own skip list, replayed in Python so the battery asks for exactly the
# rows `clock_layers_build()` binds (main/stage/orb_stage.c). The class half is
# everything the legacy projection folds into the dial face rather than binding as a
# panel — TEXT is a font row, SOUND/VALUES/PREVIEW have no panel kind at all — plus
# slot 0 of the plate, the background plate LVGL draws itself. Which panel-backed rows
# carry no pixels is the one thing checked here rather than modelled: that is the rule
# the firmware and the projection share, `orb_elems_clear_label()`.
BAT_SKIP_CLASSES = (ts.CLASS_TEXT, ts.CLASS_SOUND, ts.CLASS_VALUES, ts.CLASS_PREVIEW)


def shelf_themes():
    """Every .orbtheme in tools/orb-manager/themes/, sorted, as (name, path)."""
    if not os.path.isdir(THEMES_DIR):
        return []
    return [(n[:-len(".orbtheme")], os.path.join(THEMES_DIR, n))
            for n in sorted(os.listdir(THEMES_DIR)) if n.endswith(".orbtheme")]


def bat_elem(n, cls, slot, w, h, kind, flags=0, frame0=0):
    """A row in the writer's own vocabulary: blank_element() with the fields that matter.

    A text row is the one that names its source as "text"; an arm row names none, and the
    writer's own check_table is what makes that distinction necessary — which is the
    point of building these files with it. v6's row `size` is derived from the sprite
    catalogue, so the rows say nothing about byte counts and the bank says everything.
    """
    e = ts.blank_element()
    e.update({"n": n, "class": cls, "slot": slot, "flags": flags, "order": n,
              "n_frames": 1, "frame0": frame0, "x": 140, "y": 452, "w": w, "h": h,
              "kind": kind})
    if kind == ts.SHAPE_TEXT:
        e.update({"src": ts.SOURCES.index("text")})
    return e


BAT_SLUG = "auxtest"          # the forged files' section; the driver opens it with --sec=


def shelf_row_bad(d, cls, want):
    """True when one battery answer is not the OK the stage needs from that row.

    A hidden row answers hidden-empty and the stage skips it without a word, so it
    fails only if it refuses instead; every other row must answer ok and carry the
    row's own extent — the clear labels among them, which is the whole of BF11.
    """
    if want is None:                      # the driver says slot-carried-empty
        return d["ans"] not in ("slot-carried-empty", "ok")
    if d["ans"] != "ok" or d.get("cls") != cls:
        return True
    f = d.get("fields") or {}
    return f.get("w") != want[0] or f.get("h") != want[1]


# The four rows this seam has an opinion about, in one file: a plate that is a plane, a
# label that ships no plane at all (BF11's row), an AUX picture that DOES carry its panel
# (so the exemption cannot be read as "any aux text row"), and a hidden label (the
# stage's own skip, present so the battery sees answered-empty and refused as two words).
BAT_PLANES = [(20, 20, False), (0, 0, True), (40, 20, True), (0, 0, True)]
BAT_ROWS = ((ts.CLASS_PLATE, 1, 20, 20, ts.SHAPE_ARM, 0),
            (ts.CLASS_AUX, 20, 240, 23, ts.SHAPE_TEXT, 0),
            (ts.CLASS_AUX, 21, 40, 20, ts.SHAPE_ARM, 0),
            (ts.CLASS_AUX, 22, 100, 20, ts.SHAPE_TEXT, ts.EF_HIDDEN))


def bat_sprites():
    """The bank under those rows, offsets and byte counts derived, not believed."""
    cat, at = [], 0
    for (w, h, masked) in BAT_PLANES:
        n = plane(w, h, masked)
        cat.append({"off": at, "size": n, "w": w, "h": h, "diffx": 0, "diffy": 0})
        at += n
    return cat


def bat_elements():
    return [bat_elem(i, cls, slot, w, h, kind, flags, frame0=i)
            for (i, (cls, slot, w, h, kind, flags)) in enumerate(BAT_ROWS)]


def bat_sections():
    """The battery's file, in the shape `forge_words` forges from."""
    secs = [build(elements=bat_elements(), sprites=bat_sprites(),
                  art=bytes(sum(s["size"] for s in bat_sprites())), slug=BAT_SLUG)]
    secs[0]["abi_min"] = secs[0]["abi_max"] = ob.GEOM_ABI6
    return secs


def bat_file(tmp, tag="battery"):
    return write_bundle(tmp, bat_sections(), tag)


def battery_checks(binp, tmp):
    """A11.3's good half: the four rows answered as the dial needs them answered.

    The clear label answers ok and carries its own extent while the bank carries nothing;
    the drawn panel beside it answers the same two numbers the table gives it, which is
    the sentence that keeps the exemption from meaning "any aux text row"; the hidden one
    is a skip and not a refusal.
    """
    path = bat_file(tmp)
    for (i, (cls, slot, w, h, _kind, flags)) in enumerate(BAT_ROWS):
        lines = ask(binp, path, [(cls, slot, 0)], sec=BAT_SLUG)
        check(bool(lines), "battery row %d answered at all" % i)
        if not lines:
            continue
        d = parse(lines[0])
        if flags & ts.EF_HIDDEN:
            eq(d["ans"], "slot-carried-empty",
               "a hidden label is carried empty, which the stage skips, rather than "
               "refused, which would take the dial down")
            continue
        eq(d["ans"], "ok", "%s slot %d answers ok" % (ts.CLASS_NAMES[cls], slot))
        f = d.get("fields") or {}
        eq(f.get("w"), w, "battery row %d answers its own w" % i)
        eq(f.get("h"), h, "battery row %d answers its own h" % i)
        if i == 1:
            eq((f.get("plane_w"), f.get("plane_h"), f.get("size")), (0, 0, 0),
               "the clear label answers the empty frame the bank carries, and keeps the "
               "240x23 the caller composes onto (BF11)")


# The four hostiles are that same file with its words moved, each one the exemption's
# edge from the other side: the label row with a byte count in it (no longer an empty
# frame, so no longer exempt); the same class with a kind that is not text; a class
# that is not the label's at all; and the bench's own `clock:0` shape — the label's row
# with its class word forged to TEXT, which is a font row claiming an extent the bank
# empties, the exact refusal the held clock logged at boot and the reason the shelf
# battery's fifth theme is Skeleton. All four stay torn, and torn with the sentence
# naming their own defect — a refusal support cannot read is the failure this seam
# exists to avoid. The word indices are orbbundle's own catalogue layout, as the
# vectors above use: element word 1 is `class`, sprite words 1,2,3 are size, w, h.
HOSTILE = (
    ("a clear label whose bank row claims bytes", "label12", [("spr", 1, 1, 12)],
     (ts.CLASS_AUX, 20), "table-and-catalogue-disagree",
     ("aux", "slot 20", "12", "0x0")),
    ("a non-clear aux row at a 0x0 frame", "aux0",
     [("spr", 2, 1, 0), ("spr", 2, 2, 0), ("spr", 2, 3, 0)],
     (ts.CLASS_AUX, 21), "table-and-catalogue-disagree",
     ("aux", "slot 21", "40x20", "0x0")),
    ("a plate row at a 0x0 frame", "plate0",
     [("spr", 0, 1, 0), ("spr", 0, 2, 0), ("spr", 0, 3, 0)],
     (ts.CLASS_PLATE, 1), "table-and-catalogue-disagree",
     ("plate", "slot 1", "20x20", "0x0")),
    ("the bench's clock:0: a text row claiming 240x23 at a 0x0 frame", "text0",
     [("elem", 1, 1, ts.CLASS_TEXT)],
     (ts.CLASS_TEXT, 20), "table-and-catalogue-disagree",
     ("text", "slot 20", "240x23", "0x0")),
)


def hostile_vectors(tmp):
    """The battery reforged: four rows the exemption must not cover (A11.3)."""
    return [(forge_words(tmp, "hostile-" + tag, edits, bat_sections()), (cls, slot, 0),
             want, words, desc, BAT_SLUG)
            for (desc, tag, edits, (cls, slot), want, words) in HOSTILE]


def _bat_parse(line):
    """parse() for battery output, which may be a whole-file refusal instead of a row."""
    return parse(line) if line.startswith("q ") else {"ans": "bundle-refuse", "why": line}


# What the stage counts in `refused`: an answer that is neither an OK panel nor the
# hidden-empty skip it makes before asking. orb_elems.c keeps no counter of its own —
# the count lives in clock_layers_build() — so the battery counts refusals by answer.
# orb_elems_why()'s words for the answers that mean "this dial is not getting drawn".
BAT_REFUSALS = ("table-and-catalogue-disagree", "no-such-slot", "frame-past-the-animation",
                "bad-call", "bundle-refuse", "no-answer")


def shelf_battery(binp, tmp):
    """BF11 A11.2: every theme that ships on a card gets its dial's rows resolved.

    Each theme's own bytes are written to the scratch directory untouched and the
    reader is asked to open the section named by the file's own slug, so this walks
    shipped data rather than a fixture of ours. One dict per theme comes back; the
    caller decides whether a theme that fails is a suite failure or, under --pre-fix,
    the expected one.
    """
    out = []
    for name, f in shelf_themes():
        _hdr, secs = ob.read_bundle(f)
        blob = secs[0]["blob"]                    # every shelf theme is a one-dial card
        rows, want, is_clear_kind, n_aux_text = [], [], [], 0
        for e in blob["elements"]:
            cls, slot = e["class"], e["slot"]
            if cls in BAT_SKIP_CLASSES or (cls == ts.CLASS_PLATE and slot == 0):
                continue                          # clock_layers_build() skips it
            aux_text = cls == ts.CLASS_AUX and e["kind"] == ts.SHAPE_TEXT
            n_aux_text += 1 if aux_text else 0
            is_clear_kind.append(aux_text)
            rows.append((cls, slot, e["w"], e["h"]))
            want.append(None if (e["flags"] & ts.EF_HIDDEN) else (e["w"], e["h"]))
        path = os.path.join(tmp, "shelf-" + name + ".orbtheme")
        with open(f, "rb") as fh:
            data = fh.read()
        with open(path, "wb") as fh:
            fh.write(data)
        answers = [_bat_parse(l) for l in
                   ask(binp, path, [(c, s, 0) for (c, s, _w, _h) in rows], sec=blob["slug"])]
        if len(answers) != len(rows):
            answers += [{"ans": "no-answer", "why": ""}] * (len(rows) - len(answers))
        bad = [(r, a) for (r, a, wm) in zip(rows, answers, want) if shelf_row_bad(a, r[0], wm)]
        # Counted from what the reader answered, not from the kind: an AUX text row whose
        # panel the baker DID ship is a drawn panel, and pre-fix BF11's four themes show
        # the difference — which is the whole of what the number is for.
        n_clear = sum(1 for a, at in zip(answers, is_clear_kind)
                      if at and a["ans"] == "ok"
                      and not (a.get("fields") or {}).get("size")
                      and not (a.get("fields") or {}).get("plane_w"))
        out.append({"name": name, "path": path, "slug": blob["slug"], "rows": rows,
                    "want": want, "queries": [(c, s, 0) for (c, s, _w, _h) in rows],
                    "n_rows": len(blob["elements"]), "n_pick": len(rows),
                    "n_aux_text": n_aux_text, "n_clear": n_clear, "bad": bad,
                    "refused": sum(1 for a in answers if a["ans"] in BAT_REFUSALS)})
    return out


def shelf_battery_line(t):
    """One theme's summary, for the suite's log and for --pre-fix."""
    return ("    %-10s rows %2d bound %2d aux-text %2d clear %2d refused %d  bad %d"
            % (t["name"], t["n_rows"], t["n_pick"], t["n_aux_text"], t["n_clear"],
               t["refused"], len(t["bad"])))


def shelf_battery_checks(res):
    """A11.2: nothing refused, and every bound row answered with its own extent."""
    for t in res:
        print(shelf_battery_line(t))
        check(t["n_pick"] > 0, "%s: the battery bound any rows at all" % t["name"])
        check(not t["bad"], "%s: %d bound row(s) do not answer for their own extent "
                            "(first: %s) (BF11 A11.2)"
              % (t["name"], len(t["bad"]),
                 ("class %d slot %d answered %s: %s" % (t["bad"][0][0][0], t["bad"][0][0][1],
                                                        t["bad"][0][1]["ans"],
                                                        t["bad"][0][1].get("why", "")))
                 if t["bad"] else "-"))
        check(t["refused"] == 0, "%s: the resolver refused %d row(s) (BF11 A11.2)"
              % (t["name"], t["refused"]))


# The bench symptom, replayed as a build: BF11's whole content is that one sentence, so
# A11.1 is proven by deleting it. --pre-fix prints the failure; the mutant sweep below
# asserts it, from the same pair of strings.
PRE_FIX_REWRITE = ("const bool clear = ORB_ELEMS_CLEAR_LABEL(cls, e->kind, &sp);",
                   "const bool clear = false;")


def pre_fix_source():
    src = open(Elems_C).read()
    return (src.replace(PRE_FIX_REWRITE[0], PRE_FIX_REWRITE[1], 1)
            if src.count(PRE_FIX_REWRITE[0]) == 1 else None)


# The bench's own tally, theme by theme: §11's Evidence cites
# `logs/20261123-234353.log:389-399` — flights `9 refused`, and 85 such lines across
# flights (9), radar (9), weather (9) and pomodoro (4), with Skeleton binding at
# `refused=0`. A11.1 asks the pre-fix battery to print exactly these numbers, so the
# proof below asserts them rather than only naming the four. Re-baking a shelf theme
# with labels added or moved changes these counts on purpose: update this table from a
# fresh bench log, not from whatever the battery happens to print.
BENCH_TALLY = {"flights-scope": 9, "radar-scope": 9, "weather-scope": 9,
               "pomodoro-scope": 4, "skeleton": 0}


def pre_fix_proof(tmp):
    """A11.1, asserted: the battery against the pre-fix reader fails, on the shelf's
    four themed sections, with the refusal counts the bench logged."""
    src = pre_fix_source()
    if src is None:
        check(False, "pre-fix: the exception sentence no longer matches orb_elems.c, "
                     "so A11.1's regression cannot be replayed")
        return
    binp = compile_driver(tmp, src, tag="prefix")
    res = shelf_battery(binp, tmp)
    refused = sorted(t["name"] for t in res if t["bad"] or t["refused"])
    print("  pre-fix shelf battery (BF11 A11.1): %d theme(s) fail, %d pass"
          % (len(refused), len(res) - len(refused)))
    for t in res:
        print(shelf_battery_line(t))
    for t in res:
        want = BENCH_TALLY.get(t["name"])
        if want is None:
            continue                     # a theme added to the shelf after the bench run
        eq(t["refused"], want, "%s: the pre-fix reader refuses %d row(s), the bench "
                               "logged %d (BF11 A11.1)" % (t["name"], t["refused"], want))
    bench = sorted(("flights-scope", "radar-scope", "weather-scope", "pomodoro-scope"))
    miss = [t for t in bench if t not in refused]
    check(not miss, "pre-fix: the four themes the bench refused all fail the battery"
                    + (" (missing %s)" % ", ".join(miss) if miss else "")
                    + " (BF11 A11.1)")
    # a theme put on the shelf after the bench run (news-scope) has no bench tally: whether the
    # pre-fix reader refused it says nothing about A11.1; the fixed reader's battery holds it
    benched = [r for r in refused if r in BENCH_TALLY]
    check(benched == bench,
          "pre-fix: exactly the bench's four fail and Skeleton, all frame-is-content, "
          "binds — got %s" % benched)
    print("  pre-fix fails %s — the bench's four, with its counts" % refused)
    try:
        os.remove(binp)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# mutants: rewrite the C, and the suite must notice
# ---------------------------------------------------------------------------

# Each mutant names the file it rewrites: ten of the shipped reader, three of the
# shared BF11 rule — one at the reader's call site and two inside the header's own
# define, because a rule that stops matching either half of its condition is the
# BF10 symptom coming back, and only the shelf battery would notice.
MUTANTS = (
    ("hidden rows answer anyway",
     "if (e->flags & EF_HIDDEN) {", "if (0) {", "c"),
    ("the frame window is not checked",
     "if (frame >= e->n_frames) {", "if (0) {", "c"),
    ("a frame window off the end of the bank",
     "if (row >= sec->n_spr) {", "if (0) {", "c"),
    ("a plane of any size is believed",
     "if (!masked && !adpcm && !disc_o && !deflated && sp.size != px * 2u) {", "if (0) {", "c"),
    ("table and bank extents are not compared",
     "if (!clear && e->w && e->h && (sp.w != e->w || sp.h != e->h)) {", "if (0) {", "c"),
    ("EF_ALPHA is ignored and a theme's alpha draws opaque",
     "out->alpha    = (e->flags & EF_ALPHA) ? e->alpha : 255u;",
     "out->alpha    = 255u;", "c"),
    ("EF_HIDDEN is read as EF_ALPHA's bit",
     "#define EF_HIDDEN  0x08u", "#define EF_HIDDEN  0x01u", "c"),
    ("a loop clamps where it should wrap",
     "return e->loop ? 0u : (uint32_t)e->n_frames - 1u;",
     "return (uint32_t)e->n_frames - 1u;", "c"),
    ("a still row advances anyway",
     "if (!e || e->n_frames < 2u) return 0u;",
     "if (!e) return 0u; if (e->n_frames == 1u) return 1u;", "c"),
    ("the first row of a class answers for every slot",
     "if (e.cls == cls && e.slot == slot) return seat(sec, &e, cls, slot, frame,",
     "if (e.cls == cls) return seat(sec, &e, cls, slot, frame,", "c"),
    ("the reader stops consulting the rule (BF11's exact regression)",
     "const bool clear = ORB_ELEMS_CLEAR_LABEL(cls, e->kind, &sp);",
     "const bool clear = false;", "c"),
    ("the rule's clear-label class stops matching",
     "#define ORB_ELEMS_CLS_AUX   8u", "#define ORB_ELEMS_CLS_AUX   9u", "h"),
    ("the rule's clear-label kind stops matching",
     "#define ORB_ELEMS_AUX_TEXT  2u", "#define ORB_ELEMS_AUX_TEXT  3u", "h"),
)


def mutant_reacts(binp, path, vectors, shelf=None):
    """True when the mutant build disagrees with the shipped one, on good data OR bad.

    A relaxed guard is invisible on the well-formed golden bundle — it only changes the
    answer to a file the resolver is supposed to refuse. So every refusal vector is
    replayed here too: if the mutant returns `ok` where the clean build refuses, the
    guard mattered and this catches it.

    The shelf themes ride the same replay. The golden fixture carries one clear row on
    purpose and the shelf carries forty, so a rule that quietly stops matching is only
    loud across the themes a customer actually owns.
    """
    lines = ask(binp, path, golden_queries())
    if len(lines) != len(golden_queries()):
        return True
    for ln in lines:
        d = parse(ln)
        if d["ans"] != "ok":
            return True
        if row_differs(d["fields"], expect(name_for(d["cls"], d["slot"]), d["frame"])):
            return True
    for v in vectors:
        (p, q, want, words) = v[:4]
        lines = ask(binp, p, [q], sec=(v[5] if len(v) > 5 else None))
        d = _bat_parse(lines[0]) if lines else {"ans": "no-answer", "why": ""}
        if d["ans"] != want:
            return True
        if want != "ok" and not all(w in d.get("why", "") for w in words):
            return True          # refused, but with a sentence naming the wrong defect
    for t in (shelf or ()):
        answers = [_bat_parse(l) for l in
                   ask(binp, t["path"], [(c, s, 0) for (c, s, _w, _h) in t["rows"]],
                       sec=t["slug"])]
        if len(answers) != len(t["rows"]):
            return True
        for (r, a, wm) in zip(t["rows"], answers, t["want"]):
            if shelf_row_bad(a, r[0], wm):
                return True
    return False


def mutation_checks(tmp, path, vectors, shelf=None):
    sources = {"c": open(Elems_C).read(), "h": open(Elems_H).read()}
    caught = 0
    for i, (label, old, new, kind) in enumerate(MUTANTS):
        src = sources[kind]
        if src.count(old) != 1:
            check(False, "mutant %r no longer matches orb_elems.%s exactly once "
                         "(found %d)" % (label, kind, src.count(old)))
            continue
        body = sources["c"].replace(old, new, 1) if kind == "c" else sources["c"]
        try:
            mb = compile_driver(tmp, body, tag="mut%d" % i,
                                hdr_text=(sources["h"].replace(old, new, 1)
                                          if kind == "h" else None))
        except RuntimeError:
            caught += 1                        # refused at the compiler: still caught
            check(True, "mutant caught at the compiler: %s" % label)
            continue
        bad = mutant_reacts(mb, path, vectors, shelf)
        check(bad, "mutant went UNCAUGHT: %s" % label)
        caught += 1 if bad else 0
    print("  mutants caught %d/%d" % (caught, len(MUTANTS)))


# ---------------------------------------------------------------------------

def clean_file_refusals(binp, vectors):
    """What the shipped resolver says about every bad file it is handed.

    A vector may name the section its file carries as a sixth field; left out it is the
    fixture's `clock`, which is what every vector written before BF11 is."""
    for v in vectors:
        (p, q, want, words, desc) = v[:5]
        lines = ask(binp, p, [q], sec=(v[5] if len(v) > 5 else None))
        check(bool(lines), "%s: answered at all" % desc)
        if not lines:
            continue
        d = _bat_parse(lines[0])
        eq(d["ans"], want, "%s: refuses as %s" % (desc, want))
        for w in words:
            check(w in d.get("why", ""), "%s: names %r: %r" % (desc, w, d.get("why", "")))


def main():
    do_mut = "--mutations" in sys.argv
    if "--list-shelf" in sys.argv:              # what the battery walks, for a report
        for (name, path) in shelf_themes():
            print("%s %s" % (name, os.path.getsize(path)))
        return 0
    if not shelf_themes():
        print("host_orbelems_test: no themes in tools/orb-manager/themes/, "
              "the shelf battery has nothing to walk")
        return 1
    tmp = tempfile.mkdtemp(prefix="orbelems-")
    binp = compile_driver(tmp)
    path = write_bundle(tmp, [build()], "golden")

    # The fixture first: if the catalogue does not account for the bank byte-for-byte,
    # every offset expectation below is arithmetic about a file nobody wrote.
    cat = golden_sprites()
    eq(cat[-1]["off"] + cat[-1]["size"], len(golden_art()),
       "the fixture's catalogue accounts for its bank byte-for-byte")
    eq(sum(g[6] for g in GOLDEN), len(cat),
       "one catalogue row per frame of every golden element")

    vectors = refusal_vectors(tmp, path) + tuple(hostile_vectors(tmp))

    golden_checks(binp, path)
    clean_file_refusals(binp, vectors)
    battery_checks(binp, tmp)
    mirror_checks()
    print("  shelf battery (BF11 A11.2):")
    shelf = shelf_battery(binp, tmp)
    shelf_battery_checks(shelf)
    if do_mut:
        mutation_checks(tmp, path, vectors, shelf)
    if "--pre-fix" in sys.argv:
        # A report, not an assert: the assertion that the exception is load-bearing is
        # the mutant sweep's, and it runs on every --mutations pass.
        pre_fix_proof(tmp)

    print("host_orbelems_test: %d checks, %d failed" % (checks[0], len(failures)))
    for f in failures[:20]:
        print("  FAIL " + f)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
