#!/usr/bin/env python3
"""bake_drift.py — is a fresh re-bake the committed bake, apart from its stamps?

A shelf `.orbtheme` carries the wall-clock moment of its bake (the baked-time and serial
words in the header) and the ISO `made` stamp inside its design region, plus the two
checksums computed over bytes that include those stamps (the header CRC and the design
CRC). Every
honest re-bake of the same editor moves those and nothing else — `make_default_theme.py`
says so in its own docstring — so `git diff` can never be the drift gate across days.
This is. It compares two shelf trees file by file and allows ONLY those bytes to differ:
a re-bake that moved a pixel, a label, a bank or a font fails here, loudly, per theme.

    python3 tools/bake/bake_drift.py [--allow-new] <old-tree> <new-tree>

<old-tree> is normally the commit's tools/orb-manager/themes/ and <new-tree> a forced
re-bake of it (the Makefile's rebake-shelf-check and CI's bake-drift job make exactly
that pair). Exits 0 with one line per theme, 1 on any drift, 2 on a tree/file mismatch.
--allow-new passes a theme the old tree does not carry, saying it is new (CI's check against the
reference release: a theme added since that release, as each app's second default was for
app-platform-plan §72, has no released bake to equal; release.yml's bake-or-reuse ships its
fresh bake the same way). Without it, a missing old file fails.
"""
import os
import re
import struct
import sys

# The volatile header words, by offset: the bake stamps (10..12), the header CRC that
# covers them (28), and the design CRC that covers the design's `made` stamp (31). Measured,
# not guessed: a canonical re-bake of the committed shelf differs in exactly these words
# plus the ISO `made` string itself. Shelf files are format 3; tools/orbtheme.py reads
# format 2, so this script stays a byte comparer and does not parse the container it gates.
STAMP_WORDS = (10, 11, 12, 28, 31)
MADE_AT = re.compile(rb'"made":"[0-9TZ:.\-]+"')
W_DESIGN_OFF = 29   # word 30 is its size, word 31 its CRC


def _stamp_mask(raw):
    """Offsets of every byte a re-bake is allowed to move: the stamp words, and the
    design region's `made` string (located through the design pointer at words 29..31)."""
    mask = set()
    for w in STAMP_WORDS:
        mask.update(range(w * 4, w * 4 + 4))
    off, size = struct.unpack_from("<II", raw, W_DESIGN_OFF * 4)
    for m in MADE_AT.finditer(raw[off:off + size]):
        mask.update(range(off + m.start(), off + m.end()))
    return mask


def compare(old_path, new_path):
    """'' when new_path is old_path modulo stamps; the sentence saying what else moved."""
    a, b = open(old_path, "rb").read(), open(new_path, "rb").read()
    if len(a) != len(b):
        return "%s is %d bytes, %s is %d" % (os.path.basename(old_path), len(a),
                                             os.path.basename(new_path), len(b))
    allow = _stamp_mask(a) | _stamp_mask(b)
    moved = [i for i in range(len(a)) if a[i] != b[i] and i not in allow]
    if moved:
        first = moved[0]
        extra = "" if len(moved) == 1 else " (%d bytes in all)" % len(moved)
        return "%s differs outside the stamps: byte %#x holds %#02x, %s %#02x%s" % (
            os.path.basename(old_path), first, a[first],
            os.path.basename(new_path), b[first], extra)
    return ""


def main():
    args = sys.argv[1:]
    allow_new = args[:1] == ["--allow-new"]
    args = args[1:] if allow_new else args
    if len(args) != 2:
        sys.stderr.write("usage: bake_drift.py [--allow-new] <old-tree> <new-tree>\n")
        return 2
    old, new = args
    if not (os.path.isdir(old) and os.path.isdir(new)):
        sys.stderr.write("both arguments must be directories\n")
        return 2
    names = sorted(n for n in os.listdir(new) if n.endswith(".orbtheme"))
    if not names:
        sys.stderr.write("no .orbtheme files in %s\n" % new)
        return 2
    bad = 0
    for name in names:
        o, n = os.path.join(old, name), os.path.join(new, name)
        if not os.path.exists(o) and allow_new:
            print("%s: new since the old tree, nothing to compare (the fresh bake ships)" % name)
            continue
        if not os.path.exists(o):
            sys.stderr.write("%s: not in the old tree, cannot compare\n" % name)
            bad += 1
            continue
        why = compare(o, n)
        if why:
            sys.stderr.write("drift: %s\n" % why)
            bad += 1
        else:
            print("%s: matches the committed bake (stamps aside)" % name)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
