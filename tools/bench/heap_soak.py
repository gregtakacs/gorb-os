#!/usr/bin/env python3
"""heap_soak.py — what a running orb does with the RAM the build left it (bench F2).

The host build report says what a build costs; this says what a running orb does
with what is left. Point it at an orb and it takes one reading of
GET /api/v1/status?full=1 every --every seconds for --idle-min minutes with
nothing else going out — the quiet clock — and then spends --busy-min minutes
dialing one round of signed requests every --req-every seconds (GET /api/v1/apps,
GET /api/v1/paired, GET /api/v1/status?full=1), with a heap reading and one whole
GET / page fetch every --every seconds alongside. It writes heap.tsv, meta.json
and summary.txt into one output directory, and `compare` prints two runs'
summaries side by side — which is how the owner reads the v1.8.0 clock against
the v1.8.2 one.

`--apps-fetch` (A10.5) adds one thing per reading: the feeds the installed apps
are configured with are discovered once (GET /api/v1/apps, then each app's
settings route — every http(s) value is a feed), every feed is then GET'd by
this computer, and one status read right after the last fetch lands in the
heap.tsv row's `tls_internal_live` cell. A run with the flag is how the bench
says "the shelf fetched and the general heap stayed clean": the pass is
`tls_internal_live` maxing near zero with `fetches` all ok.

usage:
  python3 tools/bench/heap_soak.py [--store PATH] HOST run [--label TEXT]
      [--idle-min 10] [--busy-min 10] [--every 60] [--req-every 10] [--out DIR]
      [--apps-fetch]
  python3 tools/bench/heap_soak.py compare DIR_A DIR_B

Exit codes: 0 for a finished run, whatever the orb did — a soak that stops at the
first hiccup records the healthy hours nobody asked it to miss — and for one cut
short by Ctrl-C, with the files written; 2 for an orb this computer holds no
pairing for (orbsign's own sentence on stderr) or an orb that did not answer the
first reading; 1 for bad arguments, and for an --out that already holds a run,
since overwriting last week's soak with this afternoon's is the one thing a
long-running recorder may never do.

Everything goes out through orbsign (K2b §9): the status reads and the page are
OPEN and travel unsigned, and the round signs like the phone does. The fractional
minute and second flags take floats so a host test can run a whole cycle in
seconds. Stdlib only, plus orbsign and the SDK it loads by path.
"""
import argparse
import http.client
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import orbsign  # noqa: E402  (k2b §9: the one place a bench tool signs)

TIMEOUT = 15.0        # seconds on every request, per the contract
HUGE = 2 ** 48        # a heap number past this is a corrupt print, not a measurement
STATS = ("heap_internal", "heap_internal_largest", "min_free", "dma_min_free")
COLS = ("t_s", "phase", "uptime_s", "fw", "heap_internal", "heap_internal_largest",
        "min_free", "dma_free", "dma_largest", "dma_min_free", "psram_free",
        "psram_largest", "tls_live", "rst_name", "req_ok", "req_fail",
        "page_ok", "page_bytes")
ROUNDS = ("GET /api/v1/apps", "GET /api/v1/paired", "GET /api/v1/status?full=1")


class Unreachable(Exception):
    """No answer at all on the FIRST reading: the run has no baseline to soak
    against, so it is a refusal (exit 2) and not a row of dashes."""


class Ap(argparse.ArgumentParser):
    """argparse, but a bad argument exits 1 — the code this tool gives for every
    refusal that is the caller's mistake, orbsign's sentence excepted."""

    def error(self, message):
        self.print_usage(sys.stderr)
        sys.stderr.write("%s: error: %s\n" % (self.prog, message))
        sys.exit(1)


def num(v):
    """The number the orb reported, or None when it did not report one: a string,
    a bool, a negative, a fraction of a byte, a float that is not a whole one or a
    number too huge to be a heap all come back as the same None a row prints as
    "-", which is what an older firmware's missing field is too."""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        n = v
    elif isinstance(v, float):
        if not math.isfinite(v) or not v.is_integer():
            return None
        n = int(v)
    else:
        return None
    return n if 0 <= n < HUGE else None


def txt(v):
    """A string field, or None. A tab would split the row in two, so it is not one."""
    return v if isinstance(v, str) and v and "\t" not in v and "\n" not in v else None


def sub(obj, *keys):
    """Walk nested objects without ever raising: status is the orb's own bytes."""
    for k in keys:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(k)
    return obj


def fmt(v):
    return "-" if v is None else str(v)


def read_status(host, store, first=False):
    """One full status read — an OPEN route, so one request and no signature. The
    parsed object, or None for a transport failure, a refusal, or a body that is
    not a JSON object: the same nothing to a soak, and the run goes on. `first`
    turns the silence into the Unreachable the exit code hangs on."""
    try:
        st, raw, _h = orbsign.request(host, "GET", "/api/v1/status?full=1",
                                      timeout=TIMEOUT, store=store)
    except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
        if first:
            raise Unreachable(str(e)) from None
        return None
    if st != 200:
        if first:
            raise Unreachable("status answered %d" % st)
        return None
    try:
        obj = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        obj = None
    return obj if isinstance(obj, dict) else None


def fetch_page(host):
    """One GET / and whether the whole body arrived: (page_ok, page_bytes). A
    Content-Length answer must match to the byte; a chunked body that ends early,
    a reset or a timeout is page_ok=0, because the page the bench can show is the
    page that got here."""
    try:
        req = urllib.request.Request("http://%s/" % host, method="GET")
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            body = r.read()
            cl = r.headers.get("Content-Length")
            good = r.status < 400 and (cl is None or cl == str(len(body)))
            return (1 if good else 0), len(body)
    except urllib.error.HTTPError as e:
        try:
            return 0, len(e.read())
        except Exception:
            return 0, None
    except http.client.IncompleteRead as e:
        return 0, len(e.partial)
    except (urllib.error.URLError, OSError, http.client.HTTPException, ValueError):
        return 0, None


def fetch_json(host, store, path):
    """One signed GET that answers a JSON object (the apps listing and an app's
    settings route, both Orb Manager's doors), or None for any other answer: the
    same nothing a soak already knows how to carry. Unlike a status read these
    routes want the signature, so this goes through orbsign like the busy
    round's requests do."""
    try:
        st, raw, _h = orbsign.request(host, "GET", path, timeout=TIMEOUT,
                                      store=store)
    except (orbsign.NotPaired, urllib.error.URLError, OSError,
            http.client.HTTPException):
        return None
    if st != 200:
        return None
    try:
        obj = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        obj = None
    return obj if isinstance(obj, dict) else None


def discover_fetch_urls(host, store):
    """The configured GETs of every installed app, read off the device itself
    (A10.5): the installed rows of GET /api/v1/apps, and for each slug its
    settings route — every http(s) value among the answered settings is a feed
    the orb dials on its own, so it is exactly what the bench dials too. None
    means the listing did not answer: the round is retried at the next reading,
    because a soak that dropped the one busy listing would fetch nothing for
    two hours. [] is a real answer: a shelf with nothing configured."""
    listing = fetch_json(host, store, "/api/v1/apps")
    if not isinstance(listing, dict):
        return None
    rows = listing.get("installed")
    if not isinstance(rows, list):
        rows = []
    urls, seen = [], set()
    for row in rows:
        slug = txt(row.get("slug")) if isinstance(row, dict) else None
        if not slug or slug in seen:
            continue
        seen.add(slug)
        settings = fetch_json(host, store,
                              "/api/v1/apps/settings?id=" + urllib.parse.quote(slug))
        values = settings.get("values") if isinstance(settings, dict) else None
        if not isinstance(values, dict):
            continue
        for key in sorted(values):
            v = values[key]
            if isinstance(v, str) and v.startswith(("http://", "https://")):
                urls.append({"slug": slug, "key": key, "url": v})
    return urls


def apps_fetch_round(soak, host, store):
    """One --apps-fetch round (A10.5): every GET the shelf's apps are configured
    with, dialed once from this computer, and one status read after them all —
    that reading's internal tls_live is where a handshake still on the general
    heap would be caught. Discovery runs once and its answer sticks: an app's
    fetch config does not change under a soak, and only a listing that never
    answered gets retried. Returns (ok, fail, tls_live) with "-" material as
    None; the run records and goes on."""
    if soak.fetch_urls is None:
        urls = discover_fetch_urls(host, store)
        if urls is None:
            if not any(n.startswith("apps-fetch:") for n in soak.notes):
                soak.notes.append("apps-fetch: the apps listing did not answer")
            return 0, 0, None
        soak.fetch_urls = urls
        soak.meta["fetch_urls"] = urls
    ok = fail = 0
    for feed in soak.fetch_urls:
        status, _n = get_direct(feed["url"])
        if 200 <= status < 300:
            ok += 1
        else:
            fail += 1
            soak.notes.append("t=%.1f fetch %s.%s answered %d"
                              % (soak.rows[-1]["t_s"], feed["slug"],
                                 feed["key"], status))
    live = None
    obj = read_status(host, store)
    if obj is not None:
        live = num(sub(obj, "internal", "tls_live"))
    soak.fetch_ok += ok
    soak.fetch_fail += fail
    return ok, fail, live


def get_direct(url):
    """One plain GET this computer makes straight at a feed, the owner's laptop
    reaching the same service the app's own fetch does: (status, bytes), with
    status 0 for no answer at all. Redirects are urllib's to follow, so the
    status returned is the one at the end of the chain."""
    try:
        req = urllib.request.Request(url, method="GET",
                                     headers={"User-Agent": "heap_soak/1.0"})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.status, len(r.read())
    except urllib.error.HTTPError as e:
        try:
            return e.code, len(e.read())
        except Exception:
            return e.code, None
    except http.client.IncompleteRead as e:
        return 0, len(e.partial)
    except (urllib.error.URLError, OSError, http.client.HTTPException):
        return 0, None


def signed_round(host, store):
    """The busy phase's one round: three requests through orbsign, counted (ok,
    fail). A 401 — pairing gone under a factory reset — fails that request and no
    more than that; so does a transport failure, and so does the NotPaired a lost
    row raises before the socket even opens. The soak is measuring eight hours,
    not babysitting one."""
    ok = fail = 0
    for line in ROUNDS:
        method, path = line.split(" ", 1)
        try:
            st, _b, _h = orbsign.request(host, method, path, timeout=TIMEOUT,
                                         store=store)
        except (orbsign.NotPaired, urllib.error.URLError, OSError,
                http.client.HTTPException):
            st = 0
        if 200 <= st < 300:
            ok += 1
        else:
            fail += 1
    return ok, fail


def row_from(obj, t, phase, ok_n, fail_n, page):
    """One heap.tsv row out of one status body: every field that is missing, mis-
    typed or unphysical is "-", so an older firmware that reports no "internal"
    object still gets a row, and so does a body of junk."""
    o = obj if isinstance(obj, dict) else {}
    return {
        "t_s": t, "phase": phase,
        "uptime_s": num(o.get("uptime_s")),
        "fw": txt(o.get("fw")),
        "heap_internal": num(o.get("heap_internal")),
        "heap_internal_largest": num(o.get("heap_internal_largest")),
        "min_free": num(sub(o, "internal", "min_free")),
        "dma_free": num(sub(o, "internal", "dma_free")),
        "dma_largest": num(sub(o, "internal", "dma_largest")),
        "dma_min_free": num(sub(o, "internal", "dma_min_free")),
        "psram_free": num(o.get("heap_psram")),
        "psram_largest": num(sub(o, "psram", "largest")),
        "tls_live": num(sub(o, "internal", "tls_live")),
        "rst_name": txt(o.get("rst_name")),
        "req_ok": ok_n, "req_fail": fail_n,
        "page_ok": page[0] if page else None,
        "page_bytes": page[1] if page else None,
        "tls_internal_live": None,   # filled in --apps-fetch mode, after the round
        "fetch_ok": 0, "fetch_fail": 0,
    }


def progress(row):
    """The one stdout line per reading, in heap_watch's plain words."""
    print("t=%.1f phase=%s free=%s largest=%s min=%s dma_min=%s req=%d/%d" % (
        row["t_s"], row["phase"], fmt(row["heap_internal"]),
        fmt(row["heap_internal_largest"]), fmt(row["min_free"]),
        fmt(row["dma_min_free"]), row["req_ok"], row["req_fail"]), flush=True)


class Soak:
    """The run's own memory: the rows, the counters since the last row, the notes,
    and the meta.json's capture of the first reading."""

    def __init__(self, host, label):
        self.host, self.label = host, label
        self.rows = []
        self.notes = []
        self.req_ok = self.req_fail = 0
        self.fetch_ok = self.fetch_fail = 0
        self.fetch_urls = None
        self.apps_fetch = False
        self.up_prev = self.rst_prev = None
        self.t0 = time.monotonic()
        self.meta = {"label": label, "host": host,
                     "start": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime()),
                     "fw": None, "apps": [], "captured": False}

    def boot_notes(self, row):
        """One line whenever the readings say the orb is not the same boot: an
        uptime that went DOWN, or a reset reason that changed."""
        up, rst = row["uptime_s"], row["rst_name"]
        if up is not None and self.up_prev is not None and up < self.up_prev:
            self.notes.append("t=%.1f uptime_s went down %d -> %d: the orb rebooted"
                              % (row["t_s"], self.up_prev, up))
        if up is not None:
            self.up_prev = up
        if rst is not None and self.rst_prev is not None and rst != self.rst_prev:
            self.notes.append("t=%.1f rst_name changed %s -> %s"
                              % (row["t_s"], self.rst_prev, rst))
        if rst is not None:
            self.rst_prev = rst

    def capture(self, obj):
        """meta.json's one-time snapshot of the first reading: its fw and the apps'
        slugs and versions (a ledger row with no version is the double's, and gets
        a null, not a guess)."""
        if self.meta["captured"]:
            return
        o = obj if isinstance(obj, dict) else {}
        self.meta["fw"] = txt(o.get("fw"))
        apps = o.get("apps")
        if isinstance(apps, list):
            for a in apps:
                if isinstance(a, dict) and txt(a.get("slug")):
                    self.meta["apps"].append({"slug": txt(a.get("slug")),
                                              "version": txt(a.get("version"))})
        self.meta["captured"] = True

    def record(self, obj, phase, page):
        row = row_from(obj, time.monotonic() - self.t0, phase,
                       self.req_ok, self.req_fail, page)
        self.req_ok = self.req_fail = 0
        self.rows.append(row)
        self.capture(obj)
        self.boot_notes(row)
        return row


def times(dur, step, kind):
    """One phase's event schedule: every step seconds from t=0, last one at or
    before dur. Floats are allowed everywhere, so a test's 0.05 minutes is a
    phase of three real seconds."""
    out, k = [], 0
    while k * step <= dur + 1e-9:
        out.append((k * step, kind))
        k += 1
    return out


def run_phase(soak, name, host, store, dur, every, req_every, heap):
    """One phase's loop: every due event in order, rounds before readings when
    they fall together (so a phase's first row carries that round's counts), and
    a row plus its progress line at every reading. Raises Unreachable only at the
    run's very first reading."""
    ev = times(dur, every, "read")
    if req_every:
        ev = sorted(ev + times(dur, req_every, "round"),
                    key=lambda e: (e[0], e[1] == "read"))
    clock = time.monotonic()
    for when, kind in ev:
        wait = clock + when - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        if kind == "round":
            o, f = signed_round(host, store)
            soak.req_ok += o
            soak.req_fail += f
            continue
        obj = read_status(host, store, first=not soak.rows)
        page = fetch_page(host) if name == "busy" else None
        row = soak.record(obj, name, page)
        if soak.apps_fetch:
            f_ok, f_fail, live = apps_fetch_round(soak, host, store)
            row["tls_internal_live"] = live
            row["fetch_ok"], row["fetch_fail"] = f_ok, f_fail
            print("t=%.1f fetch=%d/%d tls_internal_live=%s"
                  % (row["t_s"], f_ok, f_fail, fmt(live)), flush=True)
        cols = COLS + (("tls_internal_live",) if soak.apps_fetch else ())
        heap.write("\t".join(fmt(row[c]) if c != "t_s" else "%.1f" % row["t_s"]
                             for c in cols) + "\n")
        heap.flush()
        progress(row)


def phase_summary(soak, phase):
    """The five lines one phase gets in summary.txt: min / max / last of each
    tracked number over the readings that reported one, and the request and page
    counts. Values come back as strings for the writer and the comparator alike."""
    rows = [r for r in soak.rows if r["phase"] == phase]
    out = {"label": soak.meta["label"], "host": soak.meta["host"],
           "fw": fmt(soak.meta["fw"]), "start": soak.meta["start"]}
    for f in STATS:
        vs = [r[f] for r in rows if r[f] is not None]
        out[f] = "min=%s max=%s last=%s" % (fmt(min(vs) if vs else None),
                                            fmt(max(vs) if vs else None),
                                            fmt(vs[-1] if vs else None))
    out["requests"] = "ok=%d fail=%d" % (sum(r["req_ok"] for r in rows),
                                         sum(r["req_fail"] for r in rows))
    out["page"] = "ok=%d bad=%d" % (sum(1 for r in rows if r["page_ok"] == 1),
                                    sum(1 for r in rows if r["page_ok"] == 0))
    if soak.apps_fetch:
        vs = [r["tls_internal_live"] for r in rows
              if r["tls_internal_live"] is not None]
        out["tls_internal_live"] = "min=%s max=%s last=%s" % (
            fmt(min(vs) if vs else None), fmt(max(vs) if vs else None),
            fmt(vs[-1] if vs else None))
        out["fetches"] = "ok=%d fail=%d" % (sum(r["fetch_ok"] for r in rows),
                                            sum(r["fetch_fail"] for r in rows))
    return out


def write_outputs(out_dir, soak, phases):
    """meta.json and summary.txt, from whatever the run got: Ctrl-C writes the
    same files a finished run does, about the rows that exist."""
    meta = {k: v for k, v in soak.meta.items() if k != "captured"}
    with open(os.path.join(out_dir, "meta.json"), "w") as f:
        json.dump(meta, f, indent=1)
        f.write("\n")
    with open(os.path.join(out_dir, "summary.txt"), "w") as f:
        f.write("heap_soak summary\n")
        f.write("label\t%s\nhost\t%s\nfw\t%s\nstart\t%s\nrows\t%d\n"
                % (meta["label"] or "-", meta["host"], fmt(meta["fw"]),
                   meta["start"], len(soak.rows)))
        for phase in phases:
            s = phase_summary(soak, phase)
            f.write("phase\t%s\n" % phase)
            for k in STATS:
                f.write("%s\t%s\n" % (k, s[k]))
            f.write("requests\t%s\npage\t%s\n" % (s["requests"], s["page"]))
            if soak.apps_fetch:
                f.write("tls_internal_live\t%s\nfetches\t%s\n"
                        % (s["tls_internal_live"], s["fetches"]))
        if soak.apps_fetch:
            urls = soak.meta.get("fetch_urls") or []
            f.write("apps\t%s\n" % (",".join(sorted({u["slug"] for u in urls}))
                                    if urls else "-"))
            f.write("tls_internal_live\tmax=%s\n"
                    % fmt(max([r["tls_internal_live"] for r in soak.rows
                               if r["tls_internal_live"] is not None],
                              default=None)))
        for n in soak.notes:
            f.write("note\t%s\n" % n)


def cmd_run(args):
    """The run: pre-flight, refuse a crowded --out, two phases, three files."""
    label = args.label or "run"
    out = args.out or ("./heap-soak-%s-%s"
                       % (label, time.strftime("%Y%m%d-%H%M%S")))
    if os.path.exists(out) and (not os.path.isdir(out) or os.listdir(out)):
        sys.stderr.write("heap_soak: %s exists and is not empty: refusing to "
                         "overwrite a previous run\n" % out)
        return 1
    if args.idle_min <= 0 and args.busy_min <= 0:
        sys.stderr.write("heap_soak: --idle-min and --busy-min are both zero: "
                         "there would be nothing to record\n")
        return 1
    try:                                    # the §9 pre-flight, once, before any file
        orbsign.ensure(args.host, args.store, timeout=TIMEOUT)
    except orbsign.NotPaired as e:
        sys.stderr.write("%s\n" % e)
        return 2
    except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
        sys.stderr.write("heap_soak: %s does not answer its status: %s\n"
                         % (args.host, e))
        return 2
    os.makedirs(out, exist_ok=True)
    soak = Soak(args.host, args.label)
    soak.apps_fetch = args.apps_fetch
    phases = [p for p, d in (("idle", args.idle_min), ("busy", args.busy_min))
              if d > 0]
    interrupted = False
    rc = 0
    heap = open(os.path.join(out, "heap.tsv"), "w")
    heap.write("\t".join(COLS + (("tls_internal_live",) if args.apps_fetch
                                 else ())) + "\n")
    heap.flush()
    try:
        for name, minutes in (("idle", args.idle_min), ("busy", args.busy_min)):
            if minutes <= 0:
                continue
            run_phase(soak, name, args.host, args.store, minutes * 60,
                      args.every, args.req_every if name == "busy" else 0, heap)
    except KeyboardInterrupt:
        interrupted = True
    except Unreachable as e:
        rc = 2
        sys.stderr.write("heap_soak: %s did not answer its first reading (%s)\n"
                         % (args.host, e))
    finally:
        heap.close()
        write_outputs(out, soak, phases)
    print("%s: %d rows; files in %s" % ("interrupted" if interrupted else
                                        ("stopped" if rc else "done"),
                                        len(soak.rows), out), flush=True)
    return rc


def load_run(d):
    """One run's summary, as compare wants it: meta.json's identity and the
    summary.txt's phase sections. None if the directory is not a soak run's."""
    try:
        with open(os.path.join(d, "meta.json")) as f:
            meta = json.load(f)
        with open(os.path.join(d, "summary.txt")) as f:
            text = f.read()
    except (OSError, ValueError):
        return None
    run = {"meta": meta, "phases": {}}
    phase = None
    for line in text.splitlines():
        parts = line.split("\t")
        if parts[0] == "phase" and len(parts) > 1:
            phase = parts[1]
            run["phases"][phase] = {}
        elif phase and len(parts) > 1:
            run["phases"][phase][parts[0]] = parts[1]
    return run


def clock_version(meta):
    for a in meta.get("apps") or []:
        if isinstance(a, dict) and a.get("slug") == "clock":
            return a.get("version") or "-"
    return "-"


def cmd_compare(dir_a, dir_b):
    """The two summaries side by side: identity first (label, fw, the clock's own
    version, which is the pair's whole point), then every phase's rows."""
    a, b = load_run(dir_a), load_run(dir_b)
    for d, r in ((dir_a, a), (dir_b, b)):
        if r is None:
            sys.stderr.write("heap_soak: %s is not a heap_soak output directory\n" % d)
            return 1
    print("heap_soak compare: A=%s  B=%s" % (dir_a, dir_b))
    print("%-24s %-34s %s" % ("", "A", "B"))
    for key, va, vb in (
            ("label", a["meta"].get("label") or "-", b["meta"].get("label") or "-"),
            ("fw", fmt(a["meta"].get("fw")), fmt(b["meta"].get("fw"))),
            ("clock app", clock_version(a["meta"]), clock_version(b["meta"])),
            ("host", a["meta"].get("host") or "-", b["meta"].get("host") or "-"),
            ("start", a["meta"].get("start") or "-", b["meta"].get("start") or "-")):
        print("%-24s %-34s %s" % (key, str(va)[:33], vb))
    for phase in ("idle", "busy"):
        pa, pb = a["phases"].get(phase, {}), b["phases"].get(phase, {})
        if not pa and not pb:
            continue
        print("\nphase %s" % phase)
        keys = list(STATS) + ["requests", "page"]
        if "fetches" in pa or "fetches" in pb:
            keys += ["tls_internal_live", "fetches"]
        for k in keys:
            print("  %-22s %-34s %s" % (k, pa.get(k, "-"), pb.get(k, "-")))
    return 0


def cli(argv):
    """`[--store PATH] HOST run [flags]` or `compare DIR_A DIR_B`, bad arguments
    exiting 1 through Ap."""
    if not argv or argv[0] in ("-h", "--help"):
        sys.stdout.write(__doc__.rstrip("\n") + "\n")
        return 0 if argv else 1
    if argv[0] == "compare":
        cp = Ap(prog="heap_soak.py compare")
        cp.add_argument("dir_a")
        cp.add_argument("dir_b")
        ns = cp.parse_args(argv[1:])
        return cmd_compare(ns.dir_a, ns.dir_b)
    ap = Ap(prog="heap_soak.py")
    ap.add_argument("--store", help="pairing store for the signed round "
                                    "(default: the SDK's, under $XDG_CONFIG_HOME)")
    ap.add_argument("host", help="the orb's ip or ip:port")
    ap.add_argument("command", choices=["run"], help="what to do at that host")
    ap.add_argument("--label", default="", help="what to call this run (meta.json)")
    ap.add_argument("--idle-min", type=float, default=10.0, dest="idle_min",
                    help="minutes of quiet heap readings (default 10)")
    ap.add_argument("--busy-min", type=float, default=10.0, dest="busy_min",
                    help="minutes of the signed round (default 10)")
    ap.add_argument("--every", type=float, default=60.0,
                    help="seconds between heap readings (default 60)")
    ap.add_argument("--req-every", type=float, default=10.0, dest="req_every",
                    help="seconds between signed rounds (default 10)")
    ap.add_argument("--out", default="", help="output directory (default "
                                              "./heap-soak-<label>-<time>)")
    ap.add_argument("--apps-fetch", action="store_true", dest="apps_fetch",
                    help="A10.5: at every reading, fetch every GET the "
                         "installed apps are configured with and record the "
                         "internal tls_live read right after (extra tsv "
                         "column, extra summary lines)")
    args = ap.parse_args(argv)
    if args.every <= 0 or args.req_every <= 0:
        ap.error("--every and --req-every want positive seconds")
    if args.idle_min < 0 or args.busy_min < 0:
        ap.error("--idle-min and --busy-min want non-negative minutes")
    return cmd_run(args)


if __name__ == "__main__":
    # A background job (`cmd &`, nohup, a detached CI or worker step) is started with SIGINT
    # ignored, and that survives exec: Python then never raises KeyboardInterrupt, so Ctrl-C (and
    # the host test's send_signal(SIGINT)) could not end a run with its summary. Take it back.
    import signal
    if signal.getsignal(signal.SIGINT) == signal.SIG_IGN:
        signal.signal(signal.SIGINT, signal.default_int_handler)
    sys.exit(cli(sys.argv[1:]))
