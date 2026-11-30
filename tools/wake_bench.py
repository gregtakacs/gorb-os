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
    python3 tools/wake_bench.py r1.log --reason send_theme --json
    python3 tools/wake_bench.py --self-test [--emit wake2b-selftest.log]

The baseline is a run of the same build with Reachable remotely off (or a run before the bench
build: then only its fps is compared, from the same WAKE1 lines). Exit 0 when every threshold
passes, 1 when one fails, 2 when the log holds no WAKE1 line.

Thresholds (SV39): no resets; idle internal low >= 8 KB; the lowest internal low (a download's)
not below ~3.3 KB (3300 B), and with a baseline no worse than the baseline's; fps within 5 % of the
baseline; wake p95 < 3 s (site_ms + work_ms: notify to the work fetch answered).

Wake 2b (wake2b-design §7): the same run's wakes come from different things, and the slice's claim
is about one of them - a press of Send. Every wake's reason word is kept, so the numbers are split
by reason as well as pooled (the pooled number stays for comparability with 2a's logs), and
--reason WORD runs the latency thresholds over one reason alone, which is what makes the pass
criterion say something about sends. --reason send_theme also asserts n >= 8: two samples are not
a run. Reason words are the firmware's own bytes, not normalised: a `Send_Theme` in the log is a
second key, not the first one in another case, because folding cases would hide a firmware bug.
The firmware's placeholder for a wake with no word, `reason=-`, and a wake line with no `reason`
pair at all both count under "". With --reason and no --baseline the fps check is reported SKIP,
not FAIL: a send run is minutes long and the frame-rate claim belongs to 2a's 24 h pair.

--self-test needs no orb, no port and no log: it builds a capture out of the strings below, runs the
parser, the split and the thresholds over it and over its edge cases, prints ok per assertion and
exits 0. --emit writes that log (and runs the assertions over the file written) so the same numbers
can be shown through the command line.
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
SEND_THEME_MIN_N = 8              # wake2b-design §7: the claim's run, not two samples
EMPTY_LAT = {"n": 0, "p50": None, "p95": None, "max": None}      # a reason the log never printed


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


def latencies(wakes):
    """One wake list's latencies, site_ms + work_ms, in ms. A wake whose work fetch did not answer
    (work_ms=-1, or a line cut off before it) carries no latency and is not counted here."""
    return [w["site_ms"] + w["work_ms"] for w in wakes
            if isinstance(w.get("site_ms"), int) and isinstance(w.get("work_ms"), int)
            and w["site_ms"] >= 0 and w["work_ms"] >= 0]


def pct(sorted_vals, p):
    if not sorted_vals:
        return None
    k = max(0, min(len(sorted_vals) - 1, int(round(p / 100.0 * len(sorted_vals) + 0.5)) - 1))
    return sorted_vals[k]


def lat_stats(vals):
    v = sorted(vals)
    return {"n": len(v), "p50": pct(v, 50), "p95": pct(v, 95), "max": v[-1] if v else None}


def reason_key(w):
    """The reason word of one wake, exactly as the firmware printed it (never recased: a reason
    that differs by case is a second key, which is how a firmware bug stays visible). The core
    prints "-" for a wake it has no word for, and a line cut off before the pair carries none."""
    r = w.get("reason")
    return "" if r in (None, "", "-") else str(r)


def by_reason(wakes):
    """{reason word: {"lat": [...], "nowork": n}} over the wake lines, every word its own key."""
    out = {}
    for w in wakes:
        e = out.setdefault(reason_key(w), {"lat": [], "nowork": 0})
        e["lat"] += latencies([w])
        if w.get("work_ms", -1) == -1:
            e["nowork"] += 1
    return out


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
    s["wake_latency_ms"] = lat_stats(latencies(wakes))
    groups = by_reason(wakes)
    s["wake_latency_by_reason"] = {k: lat_stats(g["lat"]) for k, g in sorted(groups.items())}
    s["wakes_without_work_by_reason"] = {k: g["nowork"] for k, g in sorted(groups.items())}
    s["wakes_without_work"] = sum(g["nowork"] for g in groups.values())
    last = minutes[-1] if minutes else {}
    for k in ("waits", "rt", "wakes", "works", "conns", "skips", "errs", "closes"):
        s[k] = last.get(k)
    s["reconnects"] = (last.get("conns") or 1) - 1 if minutes else None
    return s


def verdict(s, base, reason=None):
    out = []

    def check(name, ok, detail, skip=False):
        c = {"check": name, "pass": bool(ok), "detail": detail}
        if skip:
            c["skip"] = True
        out.append(c)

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
    elif reason is not None and not base:
        check("fps within 5 % of the baseline", True,
              "not checked: a --reason run without --baseline (the frame rate is 2a's 24 h pair's)", skip=True)
    else:
        check("fps within 5 % of the baseline", False, "no baseline given (--baseline)")
    if reason is None:
        lat = s["wake_latency_ms"]
        check("wake p95 < 3 s", lat["p95"] is not None and lat["p95"] < WAKE_P95_MAX_MS,
              "%s ms over %d wakes" % (lat["p95"], lat["n"]))
    else:
        lat = s.get("wake_latency_by_reason", {}).get(reason) or EMPTY_LAT
        nowork = s.get("wakes_without_work_by_reason", {}).get(reason, 0)
        detail = "%s over %d %s wake(s)" % ("%s ms" % lat["p95"] if lat["p95"] is not None else "no latency",
                                            lat["n"], reason)
        if lat["n"] == 0 and nowork:
            detail += ": every one of them with no work answer (work_ms=-1)"
        check("wake p95 < 3 s [%s]" % reason,
              lat["p95"] is not None and lat["p95"] < WAKE_P95_MAX_MS, detail)
        if reason == "send_theme":
            check("send_theme wakes >= %d" % SEND_THEME_MIN_N, lat["n"] >= SEND_THEME_MIN_N,
                  "n=%d send_theme wake(s) answered, %d with none" % (lat["n"], nowork))
    return out


def restrict(s, reason):
    """Wake 2b: with --reason, the run's (or the baseline's) latency numbers are that reason's, and
    the split holds that one key. The pooled wake_latency_ms keeps its shape, so 2a's readers - and
    --json's old consumers - see a number where they always saw one, and it says the run it names."""
    if s is None:
        return
    lat = s.get("wake_latency_by_reason", {}).get(reason) or dict(EMPTY_LAT)
    s["reason"] = reason
    s["wake_latency_ms"] = lat
    s["wake_latency_by_reason"] = {reason: lat}
    s["wakes_without_work_by_reason"] = {reason: s.get("wakes_without_work_by_reason", {}).get(reason, 0)}
    s["wakes_without_work"] = s["wakes_without_work_by_reason"][reason]


def minute_line(up, **kw):
    """One minute line, in the firmware's own field order (main/net/orb_reach_core.c)."""
    d = dict(on=1, site=1, reach=1, st="hold", held_by=0, int=10400, int_min=3400, int_win_min=9800,
             largest=4096, psram=6000000, waits=up // 50, rt=up // 50, wakes=0, works=0, conns=1,
             skips=0, errs=0, closes=0, fps="29.8", site_ms=-1, work_ms=-1)
    d.update(kw)
    return "[2026-11-30 10:%02d:00] WAKE1 up=%d " % (up // 60 % 60, up) + " ".join("%s=%s" % (k, v) for k, v in d.items())


def wake_line(reason, site_ms, work_ms, status=204):
    """One wake line. `reason=None` prints no reason pair at all, the way a line cut off before it reads."""
    if reason is None:
        return "WAKE1 ev=wake site_ms=%d work_ms=%d work=%d" % (site_ms, work_ms, status)
    return "WAKE1 ev=wake reason=%s site_ms=%d work_ms=%d work=%d" % (reason or "-", site_ms, work_ms, status)


# The synthetic capture: twenty-two wake lines in the order a bench host would see them - nine
# answered sends (the claim's run), six answered script wakes and one whose work fetch failed (2a's
# reason), an answered work send and a failed one, the two spellings of a wake with no word, one
# reason in the wrong case, and a last line cut off mid-pair. Plus one held minute carrying a
# download's dip, which keeps the heap checks honest, and one stop line the latency maths never sees.
SELF_SEND_THEME = [(30, 400), (32, 448), (28, 492), (35, 525), (30, 570), (40, 600), (34, 646), (31, 689), (45, 855)]
SELF_BENCH = [(20, 300), (22, 300), (24, 300), (26, 300), (28, 300), (30, 300)]
SELF_FLOOR_B = 3450                     # the held minute: a download's dip, still above the 3300 B floor


def self_minutes(n=30):
    out = []
    for i in range(1, n + 1):
        held = dict(st="held", held_by=1, int=9200, int_min=SELF_FLOOR_B, int_win_min=SELF_FLOOR_B,
                    closes=1) if i == 21 else {}
        out.append(minute_line(60 * i, **held))
    return out


def self_wakes():
    w = [wake_line("bench", *SELF_BENCH[0])]
    w += [wake_line("send_theme", s, m) for s, m in SELF_SEND_THEME[:4]]
    w.append(wake_line("send_work", 44, 690))
    w.append(wake_line("bench", *SELF_BENCH[1]))
    w.append(wake_line("", -1, -1, 0))                       # no word: the firmware prints "-"
    w += [wake_line("send_theme", s, m) for s, m in SELF_SEND_THEME[4:6]]
    w.append(wake_line("bench", *SELF_BENCH[2]))
    w.append(wake_line("Send_Theme", 30, 320))               # a case the kit must not fold away
    w.append(wake_line("bench", *SELF_BENCH[3]))
    w.append(wake_line(None, 25, 95))                        # no reason pair at all
    w.append(wake_line("send_theme", *SELF_SEND_THEME[6]))
    w.append(wake_line("bench", *SELF_BENCH[4]))
    w.append(wake_line("bench", 34, -1, 0))                  # woken, the work fetch failed
    w.append(wake_line("send_theme", *SELF_SEND_THEME[7]))
    w.append(wake_line("send_work", 44, -1, 0))              # woken, the work fetch failed
    w.append(wake_line("send_theme", *SELF_SEND_THEME[8]))
    w.append(wake_line("bench", *SELF_BENCH[5]))
    w.append("WAKE1 ev=stop code=not_covered")               # a stop: never a latency
    return w


def self_log_lines():
    """The capture as text: the minute lines, the wake lines dropped in between them, and a final line
    cut off where a capture loses its last few bytes."""
    minutes, wakes = self_minutes(), self_wakes()
    after = {}
    for i in range(len(wakes)):
        after.setdefault(i * len(minutes) // len(wakes), []).append(wakes[i])
    out = ["ESP-ROM:esp32s3-20210327", "noise I (123) wifi: state=3, connected"]
    for i, m in enumerate(minutes):
        out.append(m)
        out += after.get(i, [])
    out.append(minute_line(1860))
    out.append("WAKE1 ev=wake reason=send_theme site_ms=44 work")     # cut off mid-pair
    return out


class SelfTest:
    """--self-test: the assertions, and the three small tools they all share (path writes a log, run
    and jrun read one back through main). The imports are local so the everyday path - a bench host
    pointing this file at a capture - pays for nothing it does not use."""

    def __init__(self):
        import contextlib
        import io
        import os
        import shutil
        import tempfile
        self.contextlib, self.io = contextlib, io
        self.os, self.shutil = os, shutil
        self.results = []
        self.tmp = tempfile.mkdtemp(prefix="wake2b-selftest.")

    def ck(self, name, ok):
        passed = bool(ok)
        self.results.append(passed)
        print(("ok   " if passed else "FAIL ") + name)
        return passed

    def path(self, lines, name):
        """The lines below as a file of their own, cut off at the end like the capture they came from."""
        p = self.os.path.join(self.tmp, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        return p

    def run(self, path, *args):
        buf = self.io.StringIO()
        with self.contextlib.redirect_stdout(buf), self.contextlib.redirect_stderr(self.io.StringIO()):
            rc = main([path] + list(args))
        return rc, buf.getvalue()

    def jrun(self, path, *args):
        rc, txt = self.run(path, *args)
        try:
            return rc, txt, json.loads(txt)
        except ValueError:
            return rc, txt, {}

    def check_split(self, path):
        """The parser and the split, over two reasons interleaved with the minute lines."""
        minutes, wakes, boots = parse(path)
        s = summary(minutes, wakes, boots)
        by = s["wake_latency_by_reason"]
        self.ck("split: the capture parses (%d minute lines, %d wake lines, no reset)" % (len(minutes), len(wakes)),
                len(minutes) == 31 and len(wakes) == 22 and s["resets"] == 0)
        self.ck("split: the two reasons are two keys, each with its own n",
                by["send_theme"]["n"] == 9 and by["bench"]["n"] == 6)
        self.ck("split: send_theme's numbers are its own",
                by["send_theme"] == {"n": 9, "p50": 600, "p95": 900, "max": 900})
        self.ck("split: bench's numbers are 2a's",
                by["bench"] == {"n": 6, "p50": 326, "p95": 330, "max": 330})
        self.ck("split: an entry holds the pooled shape", set(by["send_theme"]) == set(s["wake_latency_ms"]))
        old = sorted(w["site_ms"] + w["work_ms"] for w in wakes
                     if isinstance(w.get("site_ms"), int) and isinstance(w.get("work_ms"), int)
                     and w["site_ms"] >= 0 and w["work_ms"] >= 0)
        self.ck("split: the pooled number is what 2a printed (2a's rule, recomputed: n=%d p95=%s)" %
                (len(old), pct(old, 95)),
                s["wake_latency_ms"] == lat_stats(old))
        self.ck("split: every wake lands in exactly one reason, so the split sums to the pool",
                sum(g["n"] for g in by.values()) == s["wake_latency_ms"]["n"] == 18)
        self.ck("split: the pooled p95 is still the pooled p95", s["wake_latency_ms"]["p95"] == 900)
        self.ck("split: work_ms=-1 counts as a wake without work, not as a latency",
                s["wakes_without_work"] == 4 and by["bench"]["n"] == 6
                and by["send_work"] == {"n": 1, "p50": 734, "p95": 734, "max": 734})
        self.ck("split: a stop line is ignored by the latency maths",
                "not_covered" not in by and "code" not in by and s["wakes_logged"] == 22)
        self.ck("split: a wake with no reason is reported under \"\", not dropped",
                by.get("", {}).get("n") == 1 and by[""]["max"] == 120)
        self.ck("split: the two spellings of no reason are one key",
                len([k for k in by if k in ("", "-")]) == 1)
        self.ck("split: reasons differing by case stay two keys",
                by["Send_Theme"]["n"] == 1 and by["send_theme"]["n"] == 9)
        self.ck("split: the truncated final line is a wake, and no latency",
                by["send_theme"]["n"] == 9 and s["wakes_without_work_by_reason"]["send_theme"] == 1)

    def check_reason(self, path):
        """--reason: what it asserts, and the four ways a send run must not be made to pass."""
        rc, txt = self.run(path, "--reason", "send_theme")
        self.ck("reason: --reason send_theme passes its own thresholds, exit 0", rc == 0)
        self.ck("reason: the line names the reason it measured", "wake latency [send_theme]: n=9" in txt)
        self.ck("reason: without --baseline the fps check is skipped, and says so",
                "SKIP fps within 5 % of the baseline" in txt)
        self.ck("reason: 2a's resets and heap checks stay in the run",
                "PASS no resets" in txt and "PASS idle internal low" in txt and "PASS download low" in txt)
        rc, txt, doc = self.jrun(path, "--reason", "send_theme", "--json")
        self.ck("reason: --json carries wake_latency_by_reason.send_theme.n",
                rc == 0 and doc["run"]["wake_latency_by_reason"]["send_theme"]["n"] == 9)
        self.ck("reason: --json restricts the split to that one key",
                list(doc["run"]["wake_latency_by_reason"]) == ["send_theme"])
        self.ck("reason: --json restricts the without-work counts to that one key too",
                doc["run"]["wakes_without_work_by_reason"] == {"send_theme": 1} and
                doc["run"]["wakes_without_work"] == 1)
        self.ck("reason: --json prints the p95 check line",
                any(c["check"] == "wake p95 < 3 s [send_theme]" for c in doc["verdict"]))
        self.ck("reason: --json asserts the sample count",
                any(c["check"] == "send_theme wakes >= 8" and c["pass"] for c in doc["verdict"]))
        self.ck("reason: --json leaves the pooled field where 2a read it",
                doc["run"]["wake_latency_ms"] == doc["run"]["wake_latency_by_reason"]["send_theme"])
        rc, txt = self.run(path, "--reason", "")
        self.ck("reason: --reason '' measures the no-reason bucket", rc == 0 and "wake latency []: n=1" in txt)
        rc, txt = self.run(path, "--reason", "no_such_reason")
        self.ck("reason: a word the log never printed is n=0 and a FAIL, not an error",
                rc == 1 and "no latency over 0 no_such_reason wake(s)" in txt)

    def check_fails(self, path):
        """The ways a send run must not be made to pass."""
        bench_only = self.path(self_minutes() + [wake_line("bench", *p) for p in SELF_BENCH], "bench-only.log")
        rc, txt = self.run(bench_only, "--reason", "send_theme")
        self.ck("fail: a log of bench wakes alone reports send_theme at n=0 and fails the threshold",
                rc == 1 and "FAIL wake p95 < 3 s [send_theme]" in txt and "no latency over 0 send_theme wake(s)" in txt)
        self.ck("fail: and the sample count fails with it", "FAIL send_theme wakes >= 8" in txt)
        rc, txt, doc = self.jrun(bench_only, "--reason", "send_theme", "--json")
        self.ck("fail: --json still names the reason it was given, at n=0",
                doc["run"]["wake_latency_by_reason"]["send_theme"] == dict(EMPTY_LAT))
        two = self.path(self_minutes() + [wake_line("send_theme", s, m) for s, m in SELF_SEND_THEME[:2]], "two.log")
        rc, txt = self.run(two, "--reason", "send_theme")
        self.ck("fail: two fast samples are not a run - the count fails although the p95 passes",
                rc == 1 and "PASS wake p95 < 3 s [send_theme]" in txt and "FAIL send_theme wakes >= 8" in txt)
        nojobs = self.path(self_minutes() + [wake_line("send_theme", s, -1, 0) for s, _ in SELF_SEND_THEME], "nojobs.log")
        rc, txt = self.run(nojobs, "--reason", "send_theme")
        self.ck("fail: a send whose work never answered fails the p95, naming the reason",
                rc == 1 and "FAIL wake p95 < 3 s [send_theme]" in txt and "no work answer" in txt)
        rc, txt = self.run(nojobs)
        self.ck("fail: and the pooled count of wakes without work says so",
                rc == 1 and "9 wake(s) without a work answer" in txt)
        slow = self.path(self_minutes() + [wake_line("send_theme", 40, 4000)] +
                         [wake_line("send_theme", s, m) for s, m in SELF_SEND_THEME], "slow.log")
        rc, txt = self.run(slow)
        self.ck("fail: a slow send fails the pooled check with 2a's wording, no reason in it",
                "FAIL wake p95 < 3 s" in txt and "[send_theme]" not in txt.split("FAIL wake p95 < 3 s")[1].split("\n")[0])
        rc, _ = self.run(self.path(["nothing here at all", "not a WAKE1 line"], "empty.log"))
        self.ck("fail: a log with no WAKE1 line exits 2, with and without --reason", rc == 2)
        rc, _ = self.run(path, "--reason", "send_theme")
        rc2, _ = self.run(self.path(["nothing here at all"], "empty2.log"), "--reason", "send_theme")
        self.ck("fail: --reason does not soften the empty log's exit 2", rc == 0 and rc2 == 2)

    def check_baseline(self, path):
        """--baseline, exactly as 2a used it: the flag still decides fps, and no pooled number moves."""
        base = self.path(["ESP-ROM:esp32s3-20210327"] +
                         [minute_line(60 * i, reach=0, on=0, st="off") for i in range(1, 31)], "baseline.log")
        before = summary(*parse(base))
        self.ck("baseline: a baseline log parses on its own, its pooled latency empty",
                before["wake_latency_ms"] == dict(EMPTY_LAT) and before["minutes"] == 30)
        self.ck("baseline: a run with no wake lines splits into nothing",
                before["wake_latency_by_reason"] == {} and before["wakes_without_work"] == 0)
        rc, plain = self.run(path)
        self.ck("baseline: no --baseline is still a FAIL, not a skip, as 2a left it",
                rc == 1 and "FAIL fps within 5 % of the baseline" in plain and "no baseline given" in plain)
        rc, txt = self.run(path, "--baseline", base)
        self.ck("baseline: the flag still decides fps, and nothing is skipped",
                rc == 0 and "PASS fps within 5 % of the baseline" in txt and "SKIP" not in txt)
        self.ck("baseline: the pooled line is 2a's line, wording and numbers",
                "wake latency: n=18 p50=480 p95=900 max=900 ms; 4 wake(s) without a work answer" in txt)
        self.ck("baseline: a baseline never moves the run's own latency numbers",
                "wake latency:" in plain and
                plain.split("wake latency:")[1].split("\n")[0] == txt.split("wake latency:")[1].split("\n")[0])
        rc, txt = self.run(path, "--baseline", base, "--reason", "send_theme")
        self.ck("baseline: with --reason given too, the comparison is made, not skipped",
                rc == 0 and "PASS fps within 5 % of the baseline" in txt)
        rc, txt = self.run(path, "--baseline", base, "--json")
        doc = json.loads(txt)
        self.ck("baseline: --json without --reason still reports the baseline's whole split",
                rc == 0 and doc["baseline"] and {"wake_latency_ms", "wake_latency_by_reason"} <= set(doc["baseline"])
                and doc["run"]["wake_latency_ms"] == {"n": 18, "p50": 480, "p95": 900, "max": 900})
        rc, txt = self.run(path, "--baseline", base, "--reason", "send_theme", "--json")
        self.ck("baseline: --json with --reason restricts the baseline's split the same way",
                list(json.loads(txt)["baseline"]["wake_latency_by_reason"]) == ["send_theme"])

    def check_cli(self, path):
        """The ways a bench host can point the tool at nothing, and what it says back."""
        def args(*argv):
            buf, err = self.io.StringIO(), self.io.StringIO()
            with self.contextlib.redirect_stdout(buf), self.contextlib.redirect_stderr(err):
                rc = main(list(argv))
            return rc, buf.getvalue() + err.getvalue()
        rc, txt = args()
        self.ck("cli: no log and no --self-test is exit 2, with a line that says so",
                rc == 2 and "no log given" in txt)
        rc, txt = args("--emit", self.os.path.join(self.tmp, "nowhere.log"))
        self.ck("cli: --emit on its own is refused and nothing written",
                rc == 2 and "--self-test" in txt and not self.os.path.exists(self.os.path.join(self.tmp, "nowhere.log")))
        rc, txt = args("/does/not/exist.log")
        self.ck("cli: a log that is not there is exit 2, one line, no traceback",
                rc == 2 and "cannot read" in txt and "Traceback" not in txt)
        rc, txt = args(self.tmp)
        self.ck("cli: a directory in the log's place is the same refusal", rc == 2 and "cannot read" in txt)
        rc, txt = args(self.path(self_minutes(), "nowakes.log"))
        self.ck("cli: minute lines with no wake at all still measure the channel, at n=0",
                rc == 1 and "wake latency: n=0" in txt)
        rc, txt = args(path, "--baseline", self.os.path.join(self.tmp, "gone.log"))
        self.ck("cli: a baseline that is not there is exit 2, not a silent run",
                rc == 2 and "cannot read the baseline" in txt)

    def close(self):
        self.shutil.rmtree(self.tmp, ignore_errors=True)
        print("wake_bench self-test: %d checks, %d failed" % (len(self.results), self.results.count(False)))
        return 0 if all(self.results) else 1


def self_test(emit=None):
    """--self-test: the capture built above, then every assertion over it. No orb, no port, no root,
    nothing but this file. With --emit, the assertions run over the file written: the same log the
    doc's recipe reads back through the command line."""
    lines = self_log_lines()
    st = SelfTest()
    path = st.path(lines, "wake2b-selftest.log")
    if emit:
        with open(emit, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        print("self-test: the log is %s (%d lines, the last one cut off)" % (emit, len(lines)))
        path = emit
    st.check_split(path)
    st.check_reason(path)
    st.check_fails(path)
    st.check_baseline(path)
    st.check_cli(path)
    return st.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description="The wake-channel bench's numbers from a serial log.")
    ap.add_argument("log", nargs="?", help="the serial capture (not with --self-test)")
    ap.add_argument("--baseline", help="the same orb's log with Reachable remotely off")
    ap.add_argument("--json", action="store_true", help="print the numbers as JSON")
    ap.add_argument("--reason", metavar="WORD", help="measure one wake reason (send_theme, send_work, "
                                                    '"" for none): the latency thresholds and the JSON '
                                                    "cover it alone")
    ap.add_argument("--self-test", action="store_true", help="check the parser and the split over a "
                                                            "log built in this file: no orb, no port")
    ap.add_argument("--emit", metavar="PATH", help="with --self-test, write that log to PATH first")
    a = ap.parse_args(argv)
    why = a.reason is not None          # --reason '' is a word: the one the firmware leaves empty
    if a.self_test:
        return self_test(a.emit)
    if a.emit:
        print("--emit writes the self-test's log: it goes with --self-test", file=sys.stderr)
        return 2
    if not a.log:
        print("no log given: pass a serial capture, or --self-test", file=sys.stderr)
        return 2
    try:
        minutes, wakes, boots = parse(a.log)
    except OSError as e:
        print("cannot read %s: %s" % (a.log, e.strerror or e), file=sys.stderr)
        return 2
    if not minutes:
        print("no WAKE1 lines in %s: is this the bench build's serial log?" % a.log, file=sys.stderr)
        return 2
    s = summary(minutes, wakes, boots)
    base = None
    if a.baseline:
        try:
            bm, bw, bb = parse(a.baseline)
        except OSError as e:
            print("cannot read the baseline %s: %s" % (a.baseline, e.strerror or e), file=sys.stderr)
            return 2
        base = summary(bm, bw, bb) if bm else None
    v = verdict(s, base, a.reason)
    if why:
        restrict(s, a.reason)
        restrict(base, a.reason)
    if a.json:
        print(json.dumps({"run": s, "baseline": base, "verdict": v}, indent=2))
    else:
        print("run: %s h, %d minute lines, %d wake lines%s" %
              (s["hours"], s["minutes"], s["wakes_logged"], "  reason=%s" % repr(a.reason) if why else ""))
        lat = s["wake_latency_ms"]
        print("  internal low: idle %s B, lowest %s B" % (s["idle_internal_low"], s["lowest_internal_low"]))
        print("  fps: mean %s, min %s" % (s["fps_mean"], s["fps_min"]))
        print("  wake latency%s: n=%d p50=%s p95=%s max=%s ms; %d wake(s) without a work answer" %
              (" [%s]" % a.reason if why else "", lat["n"], lat["p50"], lat["p95"], lat["max"],
               s["wakes_without_work"]))
        if not why:
            for k in sorted(s["wake_latency_by_reason"]):
                g = s["wake_latency_by_reason"][k]
                print("    %-12s n=%-3d p50=%-5s p95=%-5s max=%-5s ms%s" %
                      ("'%s'" % k if k else "(no reason)", g["n"], g["p50"], g["p95"], g["max"],
                       "  %d without a work answer" % s["wakes_without_work_by_reason"][k]
                       if s["wakes_without_work_by_reason"][k] else ""))
        print("  waits %s, round trips %s, wakes %s, works %s, reconnects %s, skips %s, errors %s, closes %s" %
              (s["waits"], s["rt"], s["wakes"], s["works"], s["reconnects"], s["skips"], s["errs"], s["closes"]))
        if base:
            print("baseline: %s h, idle low %s B, lowest %s B, fps mean %s" %
                  (base["hours"], base["idle_internal_low"], base["lowest_internal_low"], base["fps_mean"]))
        for c in v:
            print("%s %s: %s" % ("SKIP" if c.get("skip") else ("PASS" if c["pass"] else "FAIL"), c["check"], c["detail"]))
    return 0 if all(c["pass"] for c in v) else 1


if __name__ == "__main__":
    sys.exit(main())
