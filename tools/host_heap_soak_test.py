#!/usr/bin/env python3
"""
host_heap_soak_test.py — the bench's heap soak works, proved on the double.

Bench finding F2's second half: the owner compares a fresh boot's heap idle and
under signed requests, build against build (v1.8.0 vs v1.8.2), with
tools/bench/heap_soak.py. This is that tool's gate, run against the enforcing
double (`orbfake -paired -autopress`) on 127.0.0.1 — never a real orb, no
serial, no flash — and against a tiny local HTTP stub, for the status bodies a
double never answers wrong on purpose.

What it walks, in order:

  1. before any pairing exists, `run` refuses: exit 2, orbsign's sentence alone
     on stderr, and no output directory created for a run that never started;
  2. one `orbsdk.py pair` is all it takes;
  3. a full idle+busy cycle in seconds (--idle-min 0.05 --busy-min 0.05 --every
     1 --req-every 0.5): exit 0; heap.tsv has the exact header and >= 4 rows;
     idle rows carry no signed counts and no page; busy rows carry req_ok > 0 and
      req_fail 0, and the GET / is counted (the enforcing double has no /
      route: page_ok=0 with its bytes); the double's own heap numbers land
      and its absent ones are "-"; summary.txt names both phases; meta.json
      is the label,
     the host, the fw and the app ledger;
  4. `compare DIR DIR` exits 0 and shows the one label on both sides;
  5. an --out that already holds files is refused with exit 1, unchanged;
  6. bad arguments exit 1 with usage, and a dead port exits 2 on unreachability;
  7. Ctrl-C mid-run ends with exit 0 and written files;
  8. a local stub whose status body carries strings, negatives and huge numbers
     in the heap fields finishes with exit 0: those TSV cells are "-", the fields
     it answered well still land, its refused /api/v1/paired shows up as
     req_fail, and the run went on;
  9. `--apps-fetch` (A10.5): against a second stub — a shelf of two installed
     apps whose settings name the stub's own feed endpoints, one answering 200
     and one 500 — the run grows the `tls_internal_live` column, the summary
     counts the fetches and the after-read, meta.json records the discovered
     urls, and a run without the flag answers exactly the old contract.

Usage: python3 tools/host_heap_soak_test.py — builds its own binary, starts and
stops its own server on a free port, and keeps its pairing store in a temporary
XDG_CONFIG_HOME. It SKIPs only when there is no Go toolchain to build the double
with, the way host_bench_sign_test does.
"""
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BENCH = os.path.join(ROOT, "tools", "bench")
SDK_DIR = os.path.join(ROOT, "apps", "sdk")
GMOD = os.path.join(ROOT, "tools", "orb-manager")
SOAK = os.path.join(BENCH, "heap_soak.py")

HEADER = ("t_s\tphase\tuptime_s\tfw\theap_internal\theap_internal_largest\t"
          "min_free\tdma_free\tdma_largest\tdma_min_free\tpsram_free\t"
          "psram_largest\ttls_live\trst_name\treq_ok\treq_fail\tpage_ok\t"
          "page_bytes")

CHECKS = [0]
FAILURES = []


def ok(cond, label, detail=""):
    CHECKS[0] += 1
    if cond:
        print("  ok: %s" % label)
    else:
        FAILURES.append(label)
        print("  FAIL: %s%s" % (label, (": " + detail) if detail else ""))


def go():
    exe = shutil.which("go")
    if exe:
        return exe
    for cand in ("/usr/local/go/bin/go", "/usr/lib/go/bin/go"):
        if os.path.exists(cand):
            return cand
    return None


def run(cmd, env=None, timeout=120):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                       cwd=ROOT, env=env)
    return p.returncode, p.stdout, p.stderr


def soak(env, *args, **kw):
    return run([sys.executable, SOAK] + [str(a) for a in args], env=env,
               timeout=kw.get("timeout", 120))


def read_rows(path):
    """heap.tsv as (header, rows-as-dicts): the one way this test reads the tool's
    own contract line."""
    with open(path) as f:
        lines = f.read().splitlines()
    head = lines[0] if lines else ""
    rows = [dict(zip(HEADER.split("\t"), ln.split("\t"))) for ln in lines[1:]]
    return head, rows


class Orb:
    """The built double, one process, killed by this pid and no other."""

    def __init__(self, tmp, env):
        self.log = open(os.path.join(tmp, "orbfake.log"), "wb")
        self.out = open(os.path.join(tmp, "orbfake.out"), "wb")
        exe = go()
        if exe is None:
            raise SystemExit("host_heap_soak_test: no go toolchain — cannot build the double")
        subprocess.run([exe, "build", "-o", os.path.join(tmp, "orbfake"), "./cmd/orbfake"],
                       cwd=GMOD, env=dict(env, GOFLAGS="-buildvcs=false"), check=True,
                       stdout=self.log, stderr=subprocess.STDOUT)
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        self.addr = "127.0.0.1:%d" % s.getsockname()[1]
        s.close()
        self.proc = subprocess.Popen(
            [os.path.join(tmp, "orbfake"), "-addr", self.addr, "-paired", "-autopress"],
            stdout=self.out, stderr=self.log, env=env)
        deadline = time.time() + 20
        while time.time() < deadline:
            try:
                with urllib.request.urlopen("http://%s/api/v1/status" % self.addr,
                                            timeout=2) as r:
                    if r.status == 200:
                        return
            except OSError:
                time.sleep(0.1)
            if self.proc.poll() is not None:
                self._died("orbfake died on start")
        self._died("orbfake never answered")

    def _died(self, why):
        if getattr(self, "proc", None) is not None and self.proc.poll() is None:
            self.proc.kill()
        self.log.close()
        self.out.close()
        raise SystemExit("host_heap_soak_test: %s" % why)

    def stop(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        self.out.flush()
        self.log.close()
        self.out.close()


# --- the bad-status stub -----------------------------------------------------------
#
# The double never answers a heap field wrongly on purpose, and firmware F2's whole
# point is the body you cannot trust. So a second orb for this test is a ten-line
# HTTP stub: /api/v1/status says strings, negatives and huge numbers where numbers
# belong and names no auth (which is what lets orbsign skip pairing here), / answers
# with a whole page, /api/v1/apps answers 200, and /api/v1/paired answers 401 the
# way an orb does after a factory reset took the row away.

STUB_STATUS = ('{"state":"connected","fw":"stubfw","auth":0,"uptime_s":-5,'
               '"rst_name":"sw",'
               '"heap_internal":"lots","heap_internal_largest":999999999999999999999,'
               '"heap_psram":-1,"internal":{"min_free":"nine","dma_free":-3,'
               '"dma_largest":null,"dma_min_free":true,"tls_live":99999999999999999999},'
               '"psram":{"largest":"big"},"apps":"no"}')


class StubHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/v1/status":
            code, body = 200, STUB_STATUS
        elif path == "/":
            code, body = 200, '{"page":"the orb page"}'
        elif path == "/api/v1/apps":
            code, body = 200, '{"mounted":true,"count":0,"apps":[]}'
        elif path == "/api/v1/paired":
            code, body = 401, '{"error":"pair with this orb first","code":"unpaired"}'
        else:
            code, body = 404, '{"error":"no such route on this orb"}'
        raw = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *a):
        pass


def stub_server():
    s = ThreadingHTTPServer(("127.0.0.1", 0), StubHandler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s, "127.0.0.1:%d" % s.server_address[1]


# --- the fetch stub -----------------------------------------------------------
#
# A10.5 gives the soak one more duty: dial out at every feed the shelf's apps
# configure, and read the internal TLS back after. This stub is that shelf: a
# sane status body (tls_live a steady 4096, so the after-fetch column has a
# number to carry), two installed apps whose settings each name one of its own
# feed endpoints — one answering 200, one 500, so both sides of "every fetch
# worked" are on the record — and a secret-shaped setting and a unit string the
# discovery must not mistake for a feed.


class AppStubHandler(StubHandler):
    STATUS = ('{"state":"connected","fw":"fetchstub","auth":0,"uptime_s":100,'
              '"heap_internal":30000,"heap_internal_largest":15000,'
              '"internal":{"min_free":25000,"dma_min_free":20000,"tls_live":4096},'
              '"apps":[{"slug":"flights","version":"1.2.0"},'
              '{"slug":"weather","version":"0.9.1"}]}')

    def do_GET(self):
        base = "http://127.0.0.1:%d" % self.server.server_address[1]
        path = self.path.split("?")[0]
        if path == "/api/v1/status":
            return self._send(200, self.STATUS)
        if path == "/api/v1/apps":
            return self._send(200,
                              '{"mounted":true,"count":2,"apps":[],'
                              '"installed":[{"slug":"flights","compiled":true},'
                              '{"slug":"weather","compiled":true}]}')
        if path == "/api/v1/apps/settings":
            slug = "weather" if "weather" in self.path else "flights"
            return self._send(200,
                              '{"slug":"%s","title":"%s","dist":"km","settings":[],'
                              '"values":{"url":"%s/feed/%s","units":"km","key":'
                              '{"set":false,"tail":"","host":"api.adsb.lol"}}}'
                              % (slug, slug.title(), base, slug))
        if path == "/feed/flights":
            return self._send(200, "3 planes overhead")
        if path == "/feed/weather":
            return self._send(500, "the weather service had a moment")
        return StubHandler.do_GET(self)

    def _send(self, code, body):
        raw = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def main():
    if not os.path.isfile(os.path.join(SDK_DIR, "orbauth.py")):
        print("SKIP host_heap_soak_test: no SDK auth module here")
        return 0
    if go() is None:
        print("SKIP host_heap_soak_test: no go toolchain to build the double with")
        return 0

    tmp = tempfile.mkdtemp(prefix="host_heap_soak_")
    xdg = os.path.join(tmp, "xdg")
    os.makedirs(xdg, mode=0o700)
    env = dict(os.environ, XDG_CONFIG_HOME=xdg, GOFLAGS="-buildvcs=false")
    os.environ["XDG_CONFIG_HOME"] = xdg
    store = os.path.join(xdg, "gorb", "pairings.json")

    orb = Orb(tmp, env)
    addr = orb.addr
    sentence = ("%s is not paired with this computer: run python3 apps/sdk/orbsdk.py pair %s"
                % (addr, addr))
    stub, stub_addr = stub_server()
    cycle = ["--label", "test", "--idle-min", "0.05", "--busy-min", "0.05",
             "--every", "1", "--req-every", "0.5"]
    try:
        # --- 1. nothing paired: the §9 refusal, and no half-started run -----------
        out0 = os.path.join(tmp, "out-unpaired")
        rc, so, se = soak(env, addr, "run", "--out", out0, "--idle-min", "0.05",
                          "--busy-min", "0")
        ok(rc == 2 and so == "" and se == sentence + "\n"
           and not os.path.exists(out0),
           "unpaired run: exit 2, orbsign's sentence alone on stderr, no directory",
           "rc=%d out=%r err=%r" % (rc, so[:120], se[:200]))

        # --- 2. the one prerequisite -----------------------------------------------
        rc, so, se = run([sys.executable, os.path.join(SDK_DIR, "orbsdk.py"), "pair",
                          addr, "--name", "soaktest"], env=env, timeout=60)
        ok(rc == 0 and os.path.exists(store),
           "one `orbsdk.py pair` under $XDG_CONFIG_HOME is all heap_soak needs",
           "rc=%d %s" % (rc, (so + se).strip()[:300]))

        # --- 3. a full cycle against the double, in seconds -------------------------
        out1 = os.path.join(tmp, "out-cycle")
        rc, so, se = soak(env, addr, "run", "--out", out1, *cycle, timeout=150)
        ok(rc == 0 and "Traceback" not in so + se,
           "a whole idle+busy cycle exits 0", "rc=%d %s" % (rc, (so + se)[:300]))
        head, rows = read_rows(os.path.join(out1, "heap.tsv"))
        ok(head == HEADER, "heap.tsv carries the contract's header, tab for tab")
        ok(len(rows) >= 4, "heap.tsv has at least 4 rows", "%d rows" % len(rows))
        idle_rows = [r for r in rows if r["phase"] == "idle"]
        busy_rows = [r for r in rows if r["phase"] == "busy"]
        ok(idle_rows and busy_rows, "both phases produced rows",
           "%d idle %d busy" % (len(idle_rows), len(busy_rows)))
        ok(all(r["req_ok"] == "0" and r["req_fail"] == "0" and r["page_ok"] == "-"
               for r in idle_rows),
           "idle rows carry no signed counts and no page fetch")
        ok(all(int(r["req_ok"]) > 0 and r["req_fail"] == "0" for r in busy_rows),
           "every busy row carries req_ok > 0 and req_fail 0",
           "%r" % [(r["req_ok"], r["req_fail"]) for r in busy_rows])
        ok(all(r["page_ok"] == "0" and int(r["page_bytes"]) > 0 for r in busy_rows),
           "the enforcing double has no / route: recorded as page_ok=0, bytes counted",
           "%r" % [(r["page_ok"], r["page_bytes"]) for r in busy_rows])
        ok(all(r["fw"] not in ("", "-") and r["heap_internal"] == "131072"
               and r["psram_free"] == "2097152" for r in rows),
           "the double's fw stamp and heap numbers land in every row")
        ok(all(r["uptime_s"] == "-" and r["min_free"] == "-" and r["rst_name"] == "-"
               for r in rows),
           "fields the double does not report are dashes, not guesses")
        ok(rows == sorted(rows, key=lambda r: float(r["t_s"])) and
           rows[0]["t_s"] == "0.0", "rows start at t=0 and go forward")
        with open(os.path.join(out1, "summary.txt")) as f:
            summary = f.read()
        ok("phase\tidle" in summary and "phase\tbusy" in summary,
           "summary.txt names both phases", summary[:200])
        ok("requests\tok=%d fail=0" % sum(int(r["req_ok"]) for r in busy_rows)
           in summary, "summary.txt's request counts add up to the rows",
           summary[:300])
        meta = json.load(open(os.path.join(out1, "meta.json")))
        ok(meta.get("label") == "test" and meta.get("host") == addr
           and meta.get("fw") == rows[0]["fw"] and "start" in meta
           and isinstance(meta.get("apps"), list),
           "meta.json carries the label, the host, the start, the fw and the apps",
           "%r" % (meta,))

        # --- 4. compare: the same run against itself is a fine comparison ----------
        rc, so, se = soak(env, "compare", out1, out1)
        ok(rc == 0 and so.count("test") >= 2 and "clock app" in so
           and "phase idle" in so and "phase busy" in so,
           "compare of a directory with itself shows both sides and both phases",
           "rc=%d %s" % (rc, (so + se)[:300]))

        # --- 5. a crowded --out is refused, untouched -------------------------------
        rc, so, se = soak(env, addr, "run", "--out", out1, "--idle-min", "0.02",
                          "--busy-min", "0")
        head2, rows2 = read_rows(os.path.join(out1, "heap.tsv"))
        ok(rc == 1 and "refusing" in se and head2 == HEADER and len(rows2) == len(rows),
           "--out holding a previous run exits 1 and changes nothing",
           "rc=%d err=%r rows=%d" % (rc, se[:160], len(rows2)))

        # --- 6. bad arguments, and an orb that is not there --------------------------
        rc, so, se = soak(env, addr, "fly")
        ok(rc == 1 and "usage" in se.lower(),
           "a wrong command exits 1 on argparse's usage", "rc=%d %r" % (rc, se[:160]))
        rc, so, se = soak(env, addr, "run", "--every", "0")
        ok(rc == 1, "--every 0 exits 1", "rc=%d" % rc)
        dead = os.path.join(tmp, "dead-port-probe")
        rc, so, se = soak(env, "127.0.0.1:1", "run", "--out", dead)
        ok(rc == 2 and not os.path.exists(dead) and "Traceback" not in so + se,
           "a port with nothing behind it exits 2 and leaves no run directory",
           "rc=%d %r" % (rc, (so + se)[:200]))

        # --- 7. Ctrl-C ends the run early, with the files written --------------------
        out2 = os.path.join(tmp, "out-int")
        p = subprocess.Popen([sys.executable, SOAK, addr, "run", "--out", out2,
                              "--label", "sig", "--idle-min", "60", "--busy-min", "0",
                              "--every", "1"], cwd=ROOT, env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(3.0)
        if p.poll() is None:
            p.send_signal(signal.SIGINT)
        rc = p.wait(timeout=30)
        head3, rows3 = read_rows(os.path.join(out2, "heap.tsv"))
        ok(rc == 0 and head3 == HEADER and 1 <= len(rows3) < 60
           and os.path.getsize(os.path.join(out2, "summary.txt")) > 0
           and os.path.getsize(os.path.join(out2, "meta.json")) > 0,
           "Ctrl-C ends the run with exit 0 and all three files written",
           "rc=%d rows=%d" % (rc, len(rows3)))

        # --- 8. the bad-status stub: dashes, the good fields, and the run goes on ----
        out3 = os.path.join(tmp, "out-stub")
        rc, so, se = soak(env, stub_addr, "run", "--out", out3, "--label", "stub",
                          "--idle-min", "0.05", "--busy-min", "0.05", "--every", "1",
                          "--req-every", "0.5", timeout=150)
        head4, rows4 = read_rows(os.path.join(out3, "heap.tsv"))
        ok(rc == 0 and len(rows4) >= 4 and "Traceback" not in so + se,
           "the junk-body stub run finishes at exit 0 with rows",
           "rc=%d rows=%d" % (rc, len(rows4)))
        bad = [c for c in ("uptime_s", "heap_internal", "heap_internal_largest",
                           "min_free", "dma_free", "dma_largest", "dma_min_free",
                           "psram_free", "psram_largest", "tls_live")
               if any(r[c] != "-" for r in rows4)]
        ok(not bad, "string, negative and huge heap fields are all dashes", ",".join(bad))
        ok(all(r["fw"] == "stubfw" and r["rst_name"] == "sw" for r in rows4),
           "the fields the stub did answer correctly still land")
        ok(all(r["page_ok"] == "1" and int(r["page_bytes"]) > 0
               for r in rows4 if r["phase"] == "busy"),
           "the stub's whole Content-Length page is page_ok=1")
        ok(all(int(r["req_ok"]) > 0 and int(r["req_ok"]) == 2 * int(r["req_fail"])
               for r in rows4 if r["phase"] == "busy"),
           "a round whose paired-list route answers 401 counts it and the run goes on",
           "%r" % [(r["req_ok"], r["req_fail"]) for r in rows4
                   if r["phase"] == "busy"][:4])

        # --- 9. --apps-fetch: the shelf's own feeds, and the live TLS after them -----
        appstub = ThreadingHTTPServer(("127.0.0.1", 0), AppStubHandler)
        threading.Thread(target=appstub.serve_forever, daemon=True).start()
        app_addr = "127.0.0.1:%d" % appstub.server_address[1]
        out4 = os.path.join(tmp, "out-fetch")
        rc, so, se = soak(env, app_addr, "run", "--out", out4, "--label", "fetch",
                          "--idle-min", "0.05", "--busy-min", "0", "--every", "1",
                          "--apps-fetch", timeout=150)
        with open(os.path.join(out4, "heap.tsv")) as f:
            lines = f.read().splitlines()
        hcols = lines[0].split("\t")
        frows = [dict(zip(hcols, ln.split("\t"))) for ln in lines[1:]]
        ok(rc == 0 and hcols == HEADER.split("\t") + ["tls_internal_live"]
           and len(frows) >= 3 and "Traceback" not in so + se,
           "--apps-fetch runs, and its contract line grows the one new column",
           "rc=%d cols=%d rows=%d" % (rc, len(hcols), len(frows)))
        ok(all(r["tls_internal_live"] == "4096" for r in frows),
           "every reading carries the after-fetch tls_live the stub reported",
           "%r" % [r["tls_internal_live"] for r in frows][:6])
        ok(" fetch=" in so, "stdout prints the fetch round beside each reading",
           so[:300])
        with open(os.path.join(out4, "summary.txt")) as f:
            s2 = f.read()
        ok("tls_internal_live\tmin=4096 max=4096 last=4096" in s2,
           "summary.txt tracks the after-fetch column per phase", s2[:400])
        flines = [ln for ln in s2.splitlines() if ln.startswith("fetches\t")]
        counts = dict(kv.split("=") for kv in
                      (flines[0].split("\t")[1].split() if flines else []))
        ok(flines and int(counts.get("ok", 0)) >= 3 and
           int(counts.get("fail", 0)) >= 3,
           "the 200 feed and the 500 feed are both counted, round after round",
           s2[:400])
        ok("apps\tflights,weather" in s2,
           "summary.txt names the fetchers the discovery found", s2[:400])
        ok("fetch weather.url answered 500" in s2 and
           "fetch flights.url answered" not in s2,
           "the note names the feed that failed and stays silent about the one that did not")
        meta4 = json.load(open(os.path.join(out4, "meta.json")))
        ok(meta4.get("fetch_urls") == [
               {"slug": "flights", "key": "url",
                "url": "http://" + app_addr + "/feed/flights"},
               {"slug": "weather", "key": "url",
                "url": "http://" + app_addr + "/feed/weather"}],
           "meta.json records the discovered feeds, app by app",
           "%r" % (meta4.get("fetch_urls"),))
        rc, so, se = soak(env, "compare", out4, out4)
        ok(rc == 0 and "fetches" in so,
           "compare carries the fetches line for an apps-fetch run", (so + se)[:200])
        out5 = os.path.join(tmp, "out-nofetch")
        rc, so, se = soak(env, app_addr, "run", "--out", out5, "--idle-min", "0.03",
                          "--busy-min", "0", "--every", "1")
        head5, _rows5 = read_rows(os.path.join(out5, "heap.tsv"))
        with open(os.path.join(out5, "summary.txt")) as f:
            s3 = f.read()
        ok(rc == 0 and head5 == HEADER and "fetches\t" not in s3
           and "fetch_urls" not in json.load(
               open(os.path.join(out5, "meta.json"))),
           "without the flag the contract is exactly the old one, files included",
           "rc=%d head=%r" % (rc, head5[:40]))
        appstub.shutdown()
        appstub.server_close()
    finally:
        stub.shutdown()
        stub.server_close()
        orb.stop()
        shutil.rmtree(tmp, ignore_errors=True)

    print("%d/%d checks passed" % (CHECKS[0] - len(FAILURES), CHECKS[0]))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
