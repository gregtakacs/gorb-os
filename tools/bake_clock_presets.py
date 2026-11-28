#!/usr/bin/env python3
"""bake_clock_presets.py — every clock template the start sheet offers, baked to an .orbtheme by the
clock's own editor (owner, 2026-11-28: the site publishes them as the owner's shared designs).

    python3 tools/bake_clock_presets.py <out dir> [--with-start]

1. apps/clock/editor/_selftest/make_preset_designs.js writes each template's design, named after
   the template's display name (Regulator, Open tourbillon, …), and reads its fit: the live rows
   against the dial's cap, the editor's own verdict (clock-host.js fit, OrbTheme.fit).
2. apps/clock/editor/_selftest/bake-parity.js bakes every one of them through the packed hosted
   editor and the migration runner (host@1's page, clock-host.js's bake, the real door), exactly as
   the shelf's and the bench's bakes are made, and holds each bake to the editor's own picture.
   A template the picture check flags is still baked and copied, and named in the summary: the
   check models turned rows, so a dial it does not model is reported for a person to look at.
3. Each bake is read back here with orbbundle: its header names the template, its design names
   clock's version.txt (made with that release), it is within the orb's upload cap and the
   install budget, and it fits (rows within the cap). One that does not is refused and not copied.

The bakes land in <out dir> as <template>.orbtheme (skeleton is the shelf's own and is not made
here; the recommended start, "A plain clock", only with --with-start, into <out dir>/start/).
Nothing in the tree is written outside _preset-work/, scratch removed at the end; bake-parity's
log is kept beside the bakes as bake-parity.log, and its sheets under <out dir>/sheets/. Run it on the canonical bake machine (the gorb3 image): Chromium and
python3, like bake-parity.js. Exit 0 when every template was baked and fits, 1 otherwise.
"""
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, os.pardir))
sys.path.insert(0, HERE)
import orbbundle as ob          # noqa: E402

SELFTEST = os.path.join(ROOT, "apps", "clock", "editor", "_selftest")
WORK = os.path.join(ROOT, "_preset-work")


def version():
    return open(os.path.join(ROOT, "apps", "clock", "version.txt")).read().strip()


def check(path, want_name, want_version):
    """(size, why) for one bake: why is '' when it is what it should be."""
    raw = open(path, "rb").read()
    hdr = ob.parse_header3(raw)
    name = hdr.get("name") if isinstance(hdr, dict) else None
    if name != want_name:
        return len(raw), "the bake is named %r, not %r" % (name, want_name)
    if len(raw) > ob.THEME_UPLOAD_MAX:
        return len(raw), "%d B is over the %d B an orb accepts" % (len(raw), ob.THEME_UPLOAD_MAX)
    try:
        ob.check_budget(hdr["geom_size"], hdr["art_size"])
    except (KeyError, ValueError) as e:
        return len(raw), str(e)
    d, why = ob.read_design(raw)
    if d is None:
        return len(raw), "the bake carries no design: " + str(why)
    made = str(json.loads(d.decode("utf-8")).get("appVersion") or "").split("+")[0]
    if made != want_version:
        return len(raw), "the bake's design was made with %s, not clock %s" % (made or "nothing", want_version)
    return len(raw), ""


def main():
    args = sys.argv[1:]
    with_start = "--with-start" in args
    rest = [a for a in args if a != "--with-start"]
    if len(rest) != 1 or rest[0].startswith("-"):
        sys.stderr.write("usage: bake_clock_presets.py <out dir> [--with-start]\n")
        return 2
    out = os.path.abspath(rest[0])
    v = version()
    shutil.rmtree(WORK, ignore_errors=True)
    designs = os.path.join(WORK, "designs")
    try:
        r = subprocess.run(["node", os.path.join(SELFTEST, "make_preset_designs.js"), designs] + (["--with-start"] if with_start else []),
                           capture_output=True, text=True)
        if r.returncode != 0:
            sys.stderr.write(r.stdout + r.stderr)
            return 1
        presets = json.loads(r.stdout.strip().splitlines()[-1])["presets"]
        cmd = ["node", os.path.join(SELFTEST, "bake-parity.js"), "--out", os.path.join(WORK, "bake")]
        for p in presets:
            cmd += ["--design", p["file"]]
        b = subprocess.run(cmd, capture_output=True, text=True)
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, "bake-parity.log"), "w") as f:
            f.write(b.stdout + b.stderr)
        log = (b.stdout + b.stderr).strip().splitlines()
        tail = log
        # bake-parity's own picture check, per template: a FAIL line names its case first
        parity = {}
        for ln in log:
            if ln.startswith("FAIL "):
                case, _, rest_ = ln[5:].partition(": ")
                parity.setdefault(case, rest_.split("  [")[0] + (" [" + ln.split("  [", 1)[1] if "  [" in ln else ""))
        print("bake-parity: " + (tail[-1] if tail else "no output"))
        os.makedirs(out, exist_ok=True)
        bad = 0
        print("%-20s %-12s %10s  %-14s %s" % ("template", "key", "bytes", "fit", "result"))
        for p in presets:
            src = os.path.join(WORK, "bake", "bakes", p["key"] + ".orbtheme")
            fit = "%d/%d rows" % (p["rows"], p["cap"]) + ("" if p["fits"] else " OVER")
            if not os.path.exists(src):
                print("%-20s %-12s %10s  %-14s REFUSED: the editor made no bake" % (p["name"], p["key"], "-", fit))
                bad += 1
                continue
            size, why = check(src, p["name"], v)
            if not why and not p["fits"]:
                why = "too many live layers for the orb (%d of %d rows)" % (p["rows"], p["cap"])
            if why:
                print("%-20s %-12s %10d  %-14s REFUSED: %s" % (p["name"], p["key"], size, fit, why))
                bad += 1
                continue
            to = os.path.join(out, "start") if p.get("start") else out
            os.makedirs(to, exist_ok=True)
            shutil.copyfile(src, os.path.join(to, p["key"] + ".orbtheme"))
            flag = parity.get(p["key"])
            print("%-20s %-12s %10d  %-14s ok, made with clock %s%s" % (p["name"], p["key"], size, fit, v,
                  "; PARITY FLAG: " + flag if flag else "; parity ok"))
        # the picture check's sheets (editor | baked as the orb paints it | difference), one per template
        sheets = os.path.join(out, "sheets")
        os.makedirs(sheets, exist_ok=True)
        for p in presets:
            sh = os.path.join(WORK, "bake", p["key"] + "-sheet.png")
            if os.path.exists(sh):
                shutil.copyfile(sh, os.path.join(sheets, p["key"] + "-sheet.png"))
        ours = {p["key"] for p in presets}
        other = sorted(c for c in parity if c not in ours)
        if other:
            print("bake-parity's own cases failed: " + ", ".join(other))
            bad += 1
        flagged = sorted(k for k in parity if k in ours)
        if flagged:
            print("%d template(s) baked and fit but are flagged by the picture check (the baked dial, painted as "
                  "the orb does, against the editor's stage at 10:10:30): %s — look at their sheets before shipping"
                  % (len(flagged), ", ".join(flagged)))
        print("%d of %d templates baked and fit; written to %s" % (max(0, len(presets) - bad), len(presets), out))
        return 1 if bad else 0
    finally:
        shutil.rmtree(WORK, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
