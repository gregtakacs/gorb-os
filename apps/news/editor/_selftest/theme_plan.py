#!/usr/bin/env python3
"""A news theme's plan: every element's fields and the sha256 of every frame of art it names,
so two .orbtheme files can be held equal row by row and pixel by pixel without carrying either.

    python3 apps/news/editor/_selftest/theme_plan.py THEME.orbtheme...   prints {name: plan}

hand-baked.json beside this file is the plan of the two looks apps/news/art/bake_theme.py (retired
with the editor; it is in git history) baked by hand (Scope, the shelf's news-scope.orbtheme, and Paper), taken before the editor replaced
that script: bake_check.py holds the editor's templates to it. The preview (the picker's
picture) is listed apart, since the hand bake drew it with Pillow's text and the editor draws
it from the theme's own glyphs.
"""
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import orbbundle as ob          # noqa: E402

FIELDS = ("class", "flags", "order", "alpha", "slot", "n_frames", "x", "y", "w", "h", "pivot_x", "pivot_y",
          "radius", "kind", "src", "span", "vmin", "vmax", "end", "digit", "str")


def plan(path):
    import theme_schema as ts
    h, secs = ob.read_bundle(path)
    sec = secs[0]
    els, spr, art = sec["blob"]["elements"], sec["blob"]["sprites"], sec["art"]
    prev = ts.CLASS_PREVIEW
    rows, preview = [], None
    for e in els:
        # every frame's size and bytes, in order, as one digest
        dg, n = hashlib.sha256(), 0
        for i in range(int(e["frame0"]), int(e["frame0"]) + int(e["n_frames"])):
            if i >= len(spr):
                break
            s = spr[i]
            dg.update(b"%dx%d:" % (s["w"], s["h"]))
            dg.update(bytes(art[s["off"]:s["off"] + s["size"]]))
            n += 1
        rec = {k: int(e[k]) for k in FIELDS}
        rec["frames"] = "%d:%s" % (n, dg.hexdigest()[:24])
        if int(e["class"]) == prev:
            preview = rec
            continue
        rows.append(rec)
    return {"name": h["name"], "slug": sec["blob"]["slug"], "rows": rows, "preview": preview,
            "art_bytes": int(h["art_size"])}


def main():
    out = {}
    for p in sys.argv[1:]:
        out[os.path.basename(p)] = plan(p)
    json.dump(out, sys.stdout, indent=0, sort_keys=True)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
