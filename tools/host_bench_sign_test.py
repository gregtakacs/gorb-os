#!/usr/bin/env python3
"""
host_bench_sign_test.py — the K2b bench tools sign their requests, proved on the double.

Slice K2b (docs/specs/k2b-design.md §9) says the bench scripts under tools/bench/ and
tools/fbgrab.py sign like any paired caller instead of dialing the orb in the clear, and
that one helper does it: tools/bench/orbsign.py, on the SDK's own signing and the SDK's
own pairing store. This is the gate for that claim, run against the enforcing double
(`orbfake -paired -autopress`) on 127.0.0.1 — never a real orb, no serial, no flash.

What it walks, in order:

  1. before any pairing exists, the helper refuses: exit 2 and exactly §9's sentence, on
     stderr and nowhere else, both through the command and through a real tool (fbgrab);
  2. one `orbsdk.py pair` — the prerequisite §9 names — is what makes every tool work;
  3. the words `headers` prints really are curl arguments: signed 200, unsigned 401, a
     body file signs the bytes that get sent, and the same words a second time are
     refused 401 `replayed`, because the nonce is spent;
  4. the module form signs a GET and a POST, and leaves `/api/v1/status` (OPEN, K2 §6)
     unsigned — one request, no X-Orb-Sig on it;
  5. fbgrab against the double goes through the gate: the pairing sentence gone, the
     door answering, and `--store` of an empty store brings the sentence back;
  6. a signer whose first clock is 400 s ahead still gets its answer: §4's re-sync, and
     exactly two signatures for the request;
  7. a static sweep: every file under tools/bench/ that names a non-OPEN route signs
     through orbsign (or through the two bench modules that do), except the exempt
     ap_cp_test.sh, so a script added tomorrow that dials in the clear fails here;
  8. and every file this slice touched still parses: bash -n, py_compile.

Usage: python3 tools/host_bench_sign_test.py — builds its own binary, starts and stops
its own server on a free port, and keeps its pairing store in a temporary
XDG_CONFIG_HOME. It SKIPs only when there is no Go toolchain to build the double with.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BENCH = os.path.join(ROOT, "tools", "bench")
SDK_DIR = os.path.join(ROOT, "apps", "sdk")
GMOD = os.path.join(ROOT, "tools", "orb-manager")
OPEN_PATHS = ("/", "/api/v1/status", "/api/v1/sd/preview")
EXEMPT = ("ap_cp_test.sh",)
SHELL_TOOLS = ("flights_bench.sh", "store_check.sh", "bench_store.sh",
               "scan_preview_stress.sh")
PY_TOOLS = ("orbsign.py", "bench_menu_walk.py", "idle_watch.py", "theme_matrix.py",
            "dial_spans.py", "orb_watch.py", "turnsession.py", "heap_watch.py")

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


def run(cmd, env=None, timeout=90):
    """One command, its streams kept apart: §9's sentence must be on stderr ALONE."""
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                       cwd=ROOT, env=env)
    return p.returncode, p.stdout, p.stderr


class Orb:
    """The built double, one process, killed by this pid and no other."""

    def __init__(self, tmp, env):
        self.log = open(os.path.join(tmp, "orbfake.log"), "wb")
        self.out = open(os.path.join(tmp, "orbfake.out"), "wb")
        exe = go()
        if exe is None:
            raise SystemExit("host_bench_sign_test: no go toolchain — cannot build the double")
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
        raise SystemExit("host_bench_sign_test: %s" % why)

    def status(self):
        with urllib.request.urlopen("http://%s/api/v1/status" % self.addr, timeout=5) as r:
            return json.loads(r.read())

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


# The double has no ARP entry to gate on (orb_bind.gate_ip asks the LAN who owns the
# address, and this run is on loopback), so fbgrab is handed its orb's address the way a
# bench tool is handed any address: through the binding, which is what the tool reads.
# Only the two binding reads are replaced; the tool itself runs as it always does.
WRAPPER = '''
import sys
TOOLS, SCRIPT = sys.argv[1], sys.argv[2]
ADDR = __import__("os").environ["K2B_ADDR"]
sys.path.insert(0, TOOLS)
import orb_bind
orb_bind.load = lambda: {"root": TOOLS, "_bind": "(test)", "ORB_LABEL": "bench-double",
                         "ORB_BASE_MAC": "02:ca:fe:00:fa:4e", "ORB_SERIAL": "/dev/null",
                         "ORB_IP": ADDR}
orb_bind.gate_ip = lambda cfg, ip=None: ADDR
sys.argv = [SCRIPT] + sys.argv[3:]
src = open(SCRIPT, "rb").read()
exec(compile(src, SCRIPT, "exec"), {"__name__": "__main__", "__file__": SCRIPT})
'''


def sign_words(env, *args):
    """`orbsign.py [--store PATH] headers …` exactly as a shell script calls it."""
    return run([sys.executable, os.path.join(BENCH, "orbsign.py")] + list(args), env=env)


def curl(words, url, out=None):
    """The words orbsign printed, unquoted into curl — which is how the .sh tools use
    them. The exit code is curl's; -w asked for the status."""
    import shlex
    cmd = ["curl", "-s", "-m", "20", "-o", out or "/dev/null", "-w", "%{http_code}"]
    cmd += shlex.split(words) + [url]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=40, cwd=ROOT)
    return p.stdout.strip(), p.stderr


def unsigned(url, method="GET", body=None):
    """Same URL, no credentials at all: what a K2 orb says to that."""
    cmd = ["curl", "-s", "-m", "20", "-X", method, "-o", "-", "-w", "\n%{http_code}"]
    if body is not None:
        cmd += ["--data-binary", body]
    p = subprocess.run(cmd + [url], capture_output=True, text=True, timeout=40, cwd=ROOT)
    head, _, code = p.stdout.rpartition("\n")
    return code.strip(), head


def dials_unsigned(path):
    """Case 7: a file that names a route the gate checks, and does not sign for it.
    theme_matrix and fbgrab are themselves signers, so a tool that dials through one of
    them (tm.get, or fbgrab.fetch) signs too — and ap_cp_test.sh is exempt (k2b §9):
    the setup boot's hotspot door is OPEN by design and nothing can be paired yet."""
    import re
    text = open(path, "rb").read().decode("utf-8", "replace")
    named = {m.group(0) for m in re.finditer(r"/api/v1/[A-Za-z0-9_/]+", text)}
    need = sorted(named - set(OPEN_PATHS))
    if not need:
        return None
    if os.path.basename(path) in EXEMPT:
        return None
    if "orbsign" in text:
        return None
    if re.search(r"\btm\.(get|post)\b|import theme_matrix|import fbgrab", text):
        return None
    return need


def bench_files():
    out = [os.path.join(BENCH, f) for f in sorted(os.listdir(BENCH))]
    out = [p for p in out if os.path.isfile(p)]
    return out + [os.path.join(ROOT, "tools", "fbgrab.py")]


def curl_send(words, url, bodyfile=None):
    """curl with the printed words, sending the same body file that was signed."""
    import shlex
    cmd = ["curl", "-s", "-m", "30"]
    cmd += ["-X", "POST", "-H", "Content-Length: 0"] if not bodyfile else \
           ["-X", "POST", "--data-binary", "@" + bodyfile]
    p = subprocess.run(cmd + shlex.split(words) + ["-o", "-", "-w", "\n%{http_code}", url],
                       capture_output=True, text=True, timeout=60, cwd=ROOT)
    head, _, code = p.stdout.rpartition("\n")
    return code.strip(), head


def main():
    if not os.path.isfile(os.path.join(SDK_DIR, "orbauth.py")):
        print("SKIP host_bench_sign_test: no SDK auth module here")
        return 0
    if go() is None:
        print("SKIP host_bench_sign_test: no go toolchain to build the double with")
        return 0

    tmp = tempfile.mkdtemp(prefix="host_bench_")
    xdg = os.path.join(tmp, "xdg")
    os.makedirs(xdg, mode=0o700)
    env = dict(os.environ, XDG_CONFIG_HOME=xdg, GOFLAGS="-buildvcs=false")
    os.environ["XDG_CONFIG_HOME"] = xdg        # the in-process half reads the same store
    store = os.path.join(xdg, "gorb", "pairings.json")
    empty = os.path.join(tmp, "empty-pairings.json")
    wrapper = os.path.join(tmp, "addr.py")
    with open(wrapper, "w") as f:
        f.write(WRAPPER)

    def fbgrab(*args):
        """tools/fbgrab.py, as a process, at the double (see WRAPPER)."""
        return run([sys.executable, wrapper, os.path.join(ROOT, "tools"),
                    os.path.join(ROOT, "tools", "fbgrab.py")] + list(args),
                   env=dict(env, K2B_ADDR=addr), timeout=120)

    orb = Orb(tmp, env)
    addr = orb.addr
    url = "http://" + addr
    sentence = ("%s is not paired with this computer: run python3 apps/sdk/orbsdk.py pair %s"
                % (addr, addr))
    try:
        st = orb.status()
        ok(st.get("auth") == 1, "the double is enforcing (its status says auth:1)",
           "got %r" % st.get("auth"))

        # --- 1. nothing is paired yet: the refusal is the product -------------------
        rc, out, err = sign_words(env, "headers", "GET", url + "/api/v1/screen")
        ok(rc == 2 and out == "" and err == sentence + "\n",
           "headers on an unpaired orb: exit 2, empty stdout, §9's sentence alone on stderr",
           "rc=%d out=%r err=%r" % (rc, out[:120], err[:200]))
        rc, out, err = fbgrab("--out", os.path.join(tmp, "nope.bmp"))
        ok(rc == 2 and sentence in err and "Traceback" not in out + err
           and not os.path.exists(os.path.join(tmp, "nope.bmp")),
           "fbgrab before pairing exits 2 on that sentence, not on a traceback",
           "rc=%d %s" % (rc, (out + err).strip()[:300]))

        # --- 2. the one prerequisite §9 names ---------------------------------------
        rc, out, err = run([sys.executable, os.path.join(SDK_DIR, "orbsdk.py"), "pair", addr,
                            "--name", "benchtest"], env=env, timeout=60)
        ok(rc == 0 and os.path.exists(store) and "paired" in out + err,
           "one `orbsdk.py pair` under $XDG_CONFIG_HOME is all a bench tool needs",
           "rc=%d %s" % (rc, (out + err).strip()[:300]))

        # --- 3. the shell form: words for curl, each good once ----------------------
        rc, words, err = sign_words(env, "headers", "GET", url + "/api/v1/screen?turn=1")
        ok(rc == 0 and words.startswith("-H X-Orb-Caller:") and "-H X-Orb-Sig:" in words
           and "\n" not in words.rstrip("\n"),
           "headers prints one line of curl -H words, caller first and sig last",
           "rc=%d %r %r" % (rc, words[:160], err[:160]))
        code, _ = curl(words, url + "/api/v1/screen?turn=1")
        ok(code == "200", "curl with those words is answered 200 by the gate",
           "code=%s words=%s" % (code, words[:80]))
        code, body = unsigned(url + "/api/v1/screen?turn=1")
        ok(code == "401" and '"unpaired"' in body,
           "the same request without them is answered 401 unpaired",
           "code=%s %s" % (code, body.strip()[:120]))
        bodyfile = os.path.join(tmp, "mkdir.json")
        with open(bodyfile, "w") as f:
            f.write('{"note":"k2b-6 bench sign test"}\n')
        mk = url + "/api/v1/sd/mkdir?path=k2b6"
        rc, words, err = sign_words(env, "--store", store, "headers", "POST", mk, bodyfile)
        code, body = curl_send(words, mk, bodyfile)
        ok(rc == 0 and code.startswith("2"),
           "the signed POST the shell form makes reaches the route, not the gate",
           "rc=%d code=%s %s" % (rc, code, (body or err).strip()[:160]))
        code2, body2 = curl_send(words, mk, bodyfile)
        ok(code2 == "401" and '"replayed"' in body2,
           "the same words a second time answer 401 replayed, body and all",
           "code=%s %s" % (code2, body2.strip()[:160]))
        code, body = unsigned(mk, "POST", '{"note":"x"}')
        ok(code == "401" and '"unpaired"' in body,
           "and that route does answer 401 unpaired to a bare POST",
           "code=%s %s" % (code, body.strip()[:120]))

        # --- 4. the module form, the way the .py tools call it ----------------------
        sys.path.insert(0, BENCH)
        import orbsign
        sent = []
        real_send = orbsign._send

        def spy(method, host, target, body, headers, timeout):
            st, raw, hd = real_send(method, host, target, body, headers, timeout)
            sent.append((method, target, dict(headers or ()), st, raw[:160]))
            return st, raw, hd

        orbsign._send = spy
        st1, b1, h1 = orbsign.request(addr, "GET", "/api/v1/sd")
        ok(st1 == 200 and b"themes" in b1,
           "orbsign.request GETs a signed route through the gate",
           "%d %r" % (st1, b1[:120]))
        st2, b2, _h2 = orbsign.request(addr, "POST", "/api/v1/sd/mkdir?path=k2b6mod",
                                       b'{"note":"post body"}')
        ok(st2 not in (401, 403) and 200 <= st2 < 300,
           "orbsign.request signs a POST with a body", "%d %r" % (st2, b2[:160]))
        sent[:] = []
        st3, b3, _h3 = orbsign.request(addr, "GET", "/api/v1/status")
        ok(st3 == 200 and len(sent) == 1 and not any("X-Orb-Sig" in k for k in sent[0][2]),
           "status is OPEN: one request out, no signature on it, no pairing read first",
           "%r" % ([(m, t, sorted(h)) for m, t, h, _s, _b in sent],))
        sent[:] = []
        orbsign.request(addr, "GET", "/api/v1/sd/preview?id=none")
        ok(all(not any("X-Orb-Sig" in k for k in h) for _, _, h, _s, _b in sent),
           "sd/preview is OPEN too, signed by nobody", "%r" % (sent,))
        try:
            orbsign.request("127.0.0.1:1", "GET", "/api/v1/screen", timeout=2)
            raised = "nothing"
        except orbsign.NotPaired as e:
            raised = str(e)
        except (urllib.error.URLError, OSError):
            raised = ""
        ok(raised == "",
           "a dead port raises urllib's error, not NotPaired", raised[:120])
        orbsign._send = real_send

        # --- 5. fbgrab against the double: the gate, not the traceback --------------
        fbmp = os.path.join(tmp, "fb.bmp")
        rc, out, err = fbgrab("--out", fbmp)
        ok(rc == 2 and sentence not in out + err and "Traceback" not in out + err
           and "no X-Orb-FB header" in err,
           "fbgrab at a paired double is past the pairing sentence, at the door itself",
           "rc=%d %s" % (rc, (out + err).strip()[:300]))
        stf, bf, hf = orbsign.request(addr, "GET", "/api/v1/fb?fmt=bmp&wait=0")
        with open(fbmp, "wb") as f:
            f.write(bf)
        ok(stf == 200 and bf[:2] == b"BM" and os.path.getsize(fbmp) == len(bf) > 0,
           "and the signed /api/v1/fb body is what a grab writes: the bytes, unchanged",
           "%d %r" % (stf, bf[:8]))
        rc, out, err = fbgrab("--store", empty, "--out", fbmp + "2")
        ok(rc == 2 and sentence in err,
           "fbgrab --store pointing at an empty store brings the sentence back, exit 2",
           "rc=%d %s" % (rc, (out + err).strip()[:300]))

        # --- 6. a signer behind its clock: §4's re-sync, once -----------------------
        import orbauth
        real_now = orbauth.Clock.now
        skew = {"left": 400}

        def skewed(self):
            t = real_now(self)
            if skew["left"]:
                t += skew["left"]
                skew["left"] = 0        # the first signature is the early one
            return t

        orbauth.Clock.now = skewed
        orbsign._send = spy
        sent[:] = []
        try:
            st6, b6, _h6 = orbsign.request(addr, "GET", "/api/v1/sd")
        finally:
            orbauth.Clock.now = real_now
        sig = [r for r in sent if "X-Orb-Sig" in r[2]]
        ok(st6 == 200 and len(sig) == 2 and sig[0][3] == 401
           and b"stale_time" in sig[0][4] and b"themes" in b6,
           "a clock 400 s fast takes 401 stale_time, the re-sync, and one fresh signature",
           "st=%d sends=%d first=%r" % (st6, len(sig), sig[0][4][:80] if sig else None))
        orbsign._send = real_send

        # --- 7. nobody left dialing in the clear ------------------------------------
        miss = [(os.path.relpath(p, ROOT), r) for p in bench_files()
                for r in [dials_unsigned(p)] if r]
        ok(not miss, "every bench file that names a gated route signs through orbsign "
                     "(ap_cp_test.sh exempt)", "%r" % (miss,))

        # --- 8. and everything this slice touched still parses ----------------------
        bad = []
        for f in PY_TOOLS + ("../fbgrab.py",):
            p = os.path.normpath(os.path.join(BENCH, f))
            rc = subprocess.run([sys.executable, "-m", "py_compile", p],
                                capture_output=True).returncode
            if rc:
                bad.append(os.path.relpath(p, ROOT))
        for f in SHELL_TOOLS:
            p = os.path.join(BENCH, f)
            if subprocess.run(["bash", "-n", p], capture_output=True).returncode:
                bad.append(os.path.relpath(p, ROOT))
        ok(not bad, "py_compile and bash -n clean over every migrated file", ",".join(bad))
    finally:
        try:                    # undo the spies even on a mid-run failure
            orbsign._send = real_send
            orbauth.Clock.now = real_now
        except NameError:
            pass
        orb.stop()
        shutil.rmtree(tmp, ignore_errors=True)

    print("%d/%d checks passed" % (CHECKS[0] - len(FAILURES), CHECKS[0]))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())

