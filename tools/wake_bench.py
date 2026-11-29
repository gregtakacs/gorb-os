#!/usr/bin/env python3
"""wake_bench.py: the wake-channel bench's numbers out of a serial log (orb-os-net
docs/specs/services-design.md §5.3, slice 2a; the kit is docs/bench/wake-channel-bench.md).

The bench firmware prints one line a minute and one per wake:

    WAKE1 up=3600 on=1 site=1 reach=1 st=hold held_by=0 int=10432 int_min=3312 int_win_min=9800 ...
    WAKE1 ev=wake reason=bench site_ms=12 work_ms=340 work=204

Anything else on the line before "WAKE1" (a capture tool's timestamp) is ignored, and every other
line is ignored except the ROM's boot banner, which counts a reset.

    python3 tools/wake_bench.py bronze-wake.log
    python3 tools/wake_bench.py bronze-wake.log --baseline bronze-off.log
    python3 tools/wake_bench.py bronze-wake.log --json

The baseline is a run of the same build with Reachable remotely off (or a run before the bench
build: then only its fps is compared, from the same WAKE1 lines). Exit 0 when every threshold
passes, 1 when one fails, 2 when the log holds no WAKE1 line.

Thresholds (SV39): no resets; idle internal low >= 8 KB; the lowest internal low (a download's)
not below ~3.3 KB (3300 B), and with a baseline no worse than the baseline's; fps within 5 % of the
baseline; wake p95 < 3 s (site_ms + work_ms: notify to the work fetch answered).
"""
import argparse
import json
import re
import sys

LINE = re.compile(r"WAKE1 (.*)$")
PAIR = re.compile(r"([a-z_]+)=(\S+)")
BOOT = re.compile(r"(ESP-ROM:|rst:0x[0-9a-f]+ \()")

IDLE_LOW_MIN = 8 * 1024
DOWNLOAD_LOW_MIN = 3300
FPS_TOLERANCE = 0.05
WAKE_P95_MAX_MS = 3000


def num(v):
    try:
        return float(v) if "." in v else int(v)
    except ValueError:
        return v


def parse(path):
    minutes, wakes, boots = [], [], 0
    last_up = None
    with open(path, encoding="utf-8", errors="replace") as f:
        for raw in f:
            if BOOT.search(raw):
                boots += 1
                continue
            m = LINE.search(raw.rstrip("\r\n"))
            if not m:
                continue
            kv = {k: num(v) for k, v in PAIR.findall(m.group(1))}
            if kv.get("ev") == "wake":
                wakes.append(kv)
            elif "up" in kv:
                if last_up is not None and isinstance(kv["up"], int) and kv["up"] < last_up:
                    kv["_after_reset"] = True
                last_up = kv["up"] if isinstance(kv["up"], int) else last_up
                minutes.append(kv)
    return minutes, wakes, boots


def pct(sorted_vals, p):
    if not sorted_vals:
        return None
    k = max(0, min(len(sorted_vals) - 1, int(round(p / 100.0 * len(sorted_vals) + 0.5)) - 1))
    return sorted_vals[k]


def summary(minutes, wakes, boots):
    s = {"minutes": len(minutes), "wakes_logged": len(wakes)}
    resets_by_uptime = sum(1 for m in minutes if m.get("_after_reset"))
    # The first boot of a capture is not a reset; every later banner, or an uptime that went back, is.
    s["resets"] = max(resets_by_uptime, max(0, boots - 1))
    s["hours"] = round((minutes[-1]["up"] - minutes[0]["up"]) / 3600.0, 2) if len(minutes) > 1 and not resets_by_uptime else round(len(minutes) / 60.0, 2)
    prev = None
    idle_lows, all_lows = [], []
    for m in minutes:
        w = m.get("int_win_min")
        if isinstance(w, int):
            all_lows.append(w)
            busy = m.get("held_by", 0) != 0 or m.get("st") in ("held", "work")
            if prev is not None and not m.get("_after_reset"):
                busy = busy or m.get("closes", 0) != prev.get("closes", 0) or m.get("works", 0) != prev.get("works", 0)
            if not busy:
                idle_lows.append(w)
        prev = m
    s["idle_internal_low"] = min(idle_lows) if idle_lows else None
    s["lowest_internal_low"] = min([m["int_min"] for m in minutes if isinstance(m.get("int_min"), int)] + all_lows) if minutes else None
    fps = [m["fps"] for m in minutes if isinstance(m.get("fps"), (int, float)) and m.get("st") != "?"]
    s["fps_mean"] = round(sum(fps) / len(fps), 2) if fps else None
    s["fps_min"] = min(fps) if fps else None
    lat = sorted(w["site_ms"] + w["work_ms"] for w in wakes
                 if isinstance(w.get("site_ms"), int) and isinstance(w.get("work_ms"), int) and w["site_ms"] >= 0 and w["work_ms"] >= 0)
    s["wake_latency_ms"] = {"n": len(lat), "p50": pct(lat, 50), "p95": pct(lat, 95), "max": lat[-1] if lat else None}
    s["wakes_without_work"] = sum(1 for w in wakes if w.get("work_ms", -1) == -1)
    last = minutes[-1] if minutes else {}
    for k in ("waits", "rt", "wakes", "works", "conns", "skips", "errs", "closes"):
        s[k] = last.get(k)
    s["reconnects"] = (last.get("conns") or 1) - 1 if minutes else None
    return s


def verdict(s, base):
    out = []

    def check(name, ok, detail):
        out.append({"check": name, "pass": bool(ok), "detail": detail})

    check("no resets", s["resets"] == 0, "%d reset(s)" % s["resets"])
    il = s["idle_internal_low"]
    check("idle internal low >= 8 KB", il is not None and il >= IDLE_LOW_MIN, "%s B" % il)
    dl = s["lowest_internal_low"]
    floor = DOWNLOAD_LOW_MIN
    if base and base.get("lowest_internal_low") is not None:
        floor = min(DOWNLOAD_LOW_MIN, base["lowest_internal_low"])
    check("download low not below ~3.3 KB%s" % (" or the baseline's" if base else ""), dl is not None and dl >= floor,
          "%s B (floor %d B)" % (dl, floor))
    if base and base.get("fps_mean") and s.get("fps_mean") is not None:
        d = (s["fps_mean"] - base["fps_mean"]) / base["fps_mean"]
        check("fps within 5 % of the baseline", abs(d) <= FPS_TOLERANCE,
              "%.2f vs %.2f (%+.1f %%)" % (s["fps_mean"], base["fps_mean"], d * 100))
    else:
        check("fps within 5 % of the baseline", False, "no baseline given (--baseline)")
    p95 = s["wake_latency_ms"]["p95"]
    check("wake p95 < 3 s", p95 is not None and p95 < WAKE_P95_MAX_MS, "%s ms over %d wakes" % (p95, s["wake_latency_ms"]["n"]))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="The wake-channel bench's numbers from a serial log.")
    ap.add_argument("log")
    ap.add_argument("--baseline", help="the same orb's log with Reachable remotely off")
    ap.add_argument("--json", action="store_true", help="print the numbers as JSON")
    a = ap.parse_args(argv)
    minutes, wakes, boots = parse(a.log)
    if not minutes:
        print("no WAKE1 lines in %s: is this the bench build's serial log?" % a.log, file=sys.stderr)
        return 2
    s = summary(minutes, wakes, boots)
    base = None
    if a.baseline:
        bm, bw, bb = parse(a.baseline)
        base = summary(bm, bw, bb) if bm else None
    v = verdict(s, base)
    if a.json:
        print(json.dumps({"run": s, "baseline": base, "verdict": v}, indent=2))
    else:
        print("run: %s h, %d minute lines, %d wake lines" % (s["hours"], s["minutes"], s["wakes_logged"]))
        lat = s["wake_latency_ms"]
        print("  internal low: idle %s B, lowest %s B" % (s["idle_internal_low"], s["lowest_internal_low"]))
        print("  fps: mean %s, min %s" % (s["fps_mean"], s["fps_min"]))
        print("  wake latency: n=%d p50=%s p95=%s max=%s ms; %d wake(s) without a work answer" %
              (lat["n"], lat["p50"], lat["p95"], lat["max"], s["wakes_without_work"]))
        print("  waits %s, round trips %s, wakes %s, works %s, reconnects %s, skips %s, errors %s, closes %s" %
              (s["waits"], s["rt"], s["wakes"], s["works"], s["reconnects"], s["skips"], s["errs"], s["closes"]))
        if base:
            print("baseline: %s h, idle low %s B, lowest %s B, fps mean %s" %
                  (base["hours"], base["idle_internal_low"], base["lowest_internal_low"], base["fps_mean"]))
        for c in v:
            print("%s %s: %s" % ("PASS" if c["pass"] else "FAIL", c["check"], c["detail"]))
    return 0 if all(c["pass"] for c in v) else 1


if __name__ == "__main__":
    sys.exit(main())
