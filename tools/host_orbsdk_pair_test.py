#!/usr/bin/env python3
"""
Cross-language K2 test: the real apps/sdk/orbsdk.py against the real orbfake binary.

Every other pair test in this tree points at one language's own double. This one builds
tools/orb-manager/cmd/orbfake, runs it with -paired -autopress on a port of its own, and
makes the SDK pair, sign, get replayed, list, and unpair against it — the Go answer to the
python ask, over nothing but the wire docs/specs/k2-design.md draws.

  1. an install-style write to an auth orb with no stored pairing fails before it sends,
     and a raw unsigned write comes back 401 unpaired;
  2. `orbsdk.py pair` walks §3 to the end, prints the digits it computed, stores the key
     under the mac, 0600 — and the double prints the same six digits and the same name on
     its own stdout, which is all -paired says about a pairing without a glass;
  3. the same write, signed, answers 200; the paired list shows the caller;
  4. the identical bytes a second time answer 401 replayed, however valid they look;
  5. a foreign Host header answers 421 even with real credentials, and a text/plain
     pair/begin answers 415 — the gate's first steps run first;
  6. -paired-file across a restart of the binary: a new boot id, the same pairings, and the
     same stored secret still signing writes the restored gate accepts;
  7. `orbsdk.py unpair` removes the caller and forgets the key, and the next write is 401 —
     in the file too, so a reboot does not resurrect what was forgotten.

And the SDK tarball `dist` writes carries orbauth.py beside orbsdk.py, because a pairing
made from a tarball has to sign with the same code the clone ships.

Usage: python3 tools/host_orbsdk_pair_test.py — builds its own binary, starts and stops
its own server, on a free port. No orb, no hub, no fixture.
"""
import http.client
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SDK_DIR = os.path.join(ROOT, "apps", "sdk")
GMOD = os.path.join(ROOT, "tools", "orb-manager")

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


class Orb:
    """The built double, one process, killed by this pid and no other. Two of them in one
    run is the point of §6, so each writes its own transcript rather than truncating the
    last boot's."""

    boots = [0]

    def __init__(self, tmp, extra=()):
        Orb.boots[0] += 1
        said = os.path.join(tmp, "orbfake-%d" % Orb.boots[0])
        self.log = open(said + ".log", "wb")
        self.out = open(said + ".out", "wb")
        env = dict(os.environ, GOFLAGS="-buildvcs=false")
        exe = go()
        if exe is None:
            raise SystemExit("host_orbsdk_pair_test: no go toolchain — cannot build the binary")
        subprocess.run([exe, "build", "-o", os.path.join(tmp, "orbfake"), "./cmd/orbfake"],
                       cwd=GMOD, env=env, check=True,
                       stdout=self.log, stderr=subprocess.STDOUT)
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        self.addr = "127.0.0.1:%d" % port
        self.proc = subprocess.Popen(
            [os.path.join(tmp, "orbfake"), "-addr", self.addr, "-paired", "-autopress"]
            + list(extra),
            stdout=self.out, stderr=self.log)
        deadline = time.time() + 15
        while time.time() < deadline:
            try:
                with urllib.request.urlopen("http://%s/api/v1/status" % self.addr, timeout=2) as r:
                    if r.status == 200:
                        return
            except OSError:
                time.sleep(0.1)
            if self.proc.poll() is not None:
                raise SystemExit("host_orbsdk_pair_test: orbfake died on start; see %s" % self.log.name)
        raise SystemExit("host_orbsdk_pair_test: orbfake never answered; see %s" % self.log.name)

    def tail(self):
        """Everything the double has printed to stdout so far."""
        self.out.flush()
        with open(os.path.join(self.out.name), "rb") as f:
            return f.read().decode("utf-8", "replace")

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

    def status(self):
        with urllib.request.urlopen("http://%s/api/v1/status" % self.addr, timeout=5) as r:
            return json.loads(r.read())


def raw(method, addr, path, headers=(), body=None):
    """One http.client call with exactly these headers — Host and Content-Type included,
    because the gate answers on the wire, not on what urllib thought to add."""
    host, port = addr.split(":")
    c = http.client.HTTPConnection(host, int(port), timeout=10)
    c.request(method, path, body=body, headers=dict(headers))
    r = c.getresponse()
    data = r.read().decode("utf-8", "replace")
    c.close()
    return r.status, data


def run(cmd, timeout=60):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout + p.stderr


def main():
    if not os.path.isfile(os.path.join(SDK_DIR, "orbauth.py")):
        print("SKIP host_orbsdk_pair_test: no SDK auth module here")
        return 0
    sys.path.insert(0, SDK_DIR)
    import orbauth
    import orbsdk

    tmp = tempfile.mkdtemp(prefix="host_orbsdk_")
    store = os.path.join(tmp, "pairings.json")
    orbfile = os.path.join(tmp, "orb-pairings.json")
    flags = ["-paired-file", orbfile]
    orb = Orb(tmp, extra=flags)
    try:
        st = orb.status()
        ok(st.get("auth") == 1, "the enforcing double says auth:1 on /api/v1/status",
           "got %r" % st.get("auth"))
        mac, boot, epoch = str(st.get("mac")), str(st.get("boot")), int(st.get("epoch"))

        # 1. an unpaired write: the SDK refuses to send, the orb refuses to read
        try:
            orbsdk._post(orb.addr, "/api/v1/sd/app?overwrite=1", b"fake container bytes", store)
            raised = ""
        except SystemExit as e:
            raised = str(e)
        ok("needs pairing first" in raised,
           "orbsdk fails an install-style write before sending it", raised)
        code, body = raw("POST", orb.addr, "/api/v1/sd/app?overwrite=1",
                         [("Content-Type", "application/octet-stream")], b"fake container bytes")
        ok(code == 401 and json.loads(body).get("code") == "unpaired",
           "the raw unsigned write answers 401 unpaired", "%d %s" % (code, body.strip()))

        # 2. the handshake, through the real command line
        rc, out = run([sys.executable, os.path.join(SDK_DIR, "orbsdk.py"), "pair", orb.addr,
                       "--name", "hosttest", "--store", store], timeout=40)
        ok(rc == 0 and "Check the orb shows" in out and "paired" in out,
           "`pair` completes with -autopress pressing", out.strip()[:400])
        said = orb.tail()
        shown = re.search(r'orbfake: pairing code (\d{6}) for "hosttest"', said)
        m = re.search(r"orb shows ([0-9 ]+),", out)
        ours = re.sub(r"[^0-9]", "", m.group(1)) if m else ""
        ok(shown is not None and ours and shown.group(1) == ours,
           "-paired prints the code the caller computed and the name it is for",
           "fake said %r, the sdk saw %r in %r" % (shown and shown.group(0), ours, said.strip()[-200:]))
        mode = stat.S_IMODE(os.stat(store).st_mode) if os.path.exists(store) else 0
        row = {}
        if os.path.exists(store):
            with open(store) as f:
                data = json.load(f)
            row = data.get(mac) or {}
        ok(mode == 0o600, "the store file is mode 0600", "octal %o" % mode)
        ok(len(row) == 4 and len(row.get("id", "")) == 16 and len(row.get("secret", "")) == 64
           and row.get("host") == orb.addr and row.get("name") == "hosttest",
           "the row is {id, secret, host, name} under the mac's key", json.dumps(row)[:200])

        # 3. the same write, signed, answers 200 — and the paired list proves the caller
        st2, txt2 = orbsdk._post(orb.addr, "/api/v1/config", b'{"tz":"UTC"}', store)
        ok(st2 == 200 and "zoned" in txt2, "the SDK signs a write the gate accepts",
           "%d %s" % (st2, txt2.strip()))
        rc, out = run([sys.executable, os.path.join(SDK_DIR, "orbsdk.py"), "paired", orb.addr,
                       "--store", store], timeout=20)
        ok(rc == 0 and row.get("id") in out and "sdk" in out,
           "`paired` lists us as kind sdk over a signed GET", out.strip()[:300])

        # 4. byte-for-byte replay: valid twice is once too many
        secret = bytes.fromhex(row["secret"])
        hdrs = orbauth.sign(secret, "POST", "/api/v1/config", b'{"tz":"UTC"}', epoch,
                            "ab" * 16, boot, row["id"])
        hdrs["Content-Type"] = "application/json"
        c1, b1 = raw("POST", orb.addr, "/api/v1/config", hdrs.items(), b'{"tz":"UTC"}')
        c2, b2 = raw("POST", orb.addr, "/api/v1/config", hdrs.items(), b'{"tz":"UTC"}')
        ok(c1 == 200 and c2 == 401 and json.loads(b2).get("code") == "replayed",
           "the identical second request answers 401 replayed",
           "%d then %d: %s" % (c1, c2, b2.strip()))

        # 5. the gate's first steps run first: host before credentials, type before pairing
        bad = dict(hdrs)
        bad["Host"] = "evil.example"
        bad["X-Orb-Nonce"] = "cd" * 16          # a fresh nonce: only the Host differs
        c3, b3 = raw("GET", orb.addr, "/api/v1/paired", bad.items())
        ok(c3 == 421 and json.loads(b3).get("code") == "wrong_host",
           "a foreign Host answers 421 with the credentials in hand", "%d %s" % (c3, b3.strip()))
        c4, b4 = raw("POST", orb.addr, "/api/v1/pair/begin",
                     [("Content-Type", "text/plain")], b'{"name":"x","kind":"sdk","commit":"00"}')
        ok(c4 == 415 and json.loads(b4).get("code") == "json_only",
           "a text/plain pair/begin answers 415 json_only", "%d %s" % (c4, b4.strip()))

        # 6. -paired-file across a restart: §4's boot id changes every boot and the
        #    list must not, which is the file's whole reason to exist. Same flags and
        #    the same store file; only the process, its port and its boot id are new.
        orb.stop()
        orb = Orb(tmp, extra=flags)
        st4 = orb.status()
        ok(str(st4.get("boot")) != boot and str(st4.get("mac")) == mac,
           "-paired-file: the restart is a new boot on the same orb",
           "%s then %s" % (boot, st4.get("boot")))
        rc, out = run([sys.executable, os.path.join(SDK_DIR, "orbsdk.py"), "paired", orb.addr,
                       "--store", store], timeout=20)
        ok(rc == 0 and row.get("id") in out,
           "-paired-file: the SDK's caller is still on the orb after the reboot",
           out.strip()[:300])
        st5, txt5 = orbsdk._post(orb.addr, "/api/v1/config", b'{"tz":"Europe/Berlin"}', store)
        ok(st5 == 200 and "zoned" in txt5,
           "-paired-file: the same stored secret signs a write the restored gate accepts",
           "%d %s" % (st5, txt5.strip()))

        # 7. unpair takes the caller off the orb and out of the store, and the next
        #    signed write finds nobody behind the id
        rc, out = run([sys.executable, os.path.join(SDK_DIR, "orbsdk.py"), "unpair", orb.addr,
                       row["id"], "--store", store], timeout=20)
        gone = not os.path.exists(store) or mac not in json.load(open(store))
        ok(rc == 0 and gone, "`unpair` removes the caller and forgets the key", out.strip()[:200])
        hdrs2 = orbauth.sign(secret, "POST", "/api/v1/config", b'{"tz":"UTC"}', epoch,
                             "ef" * 16, boot, row["id"])
        hdrs2["Content-Type"] = "application/json"
        c5, b5 = raw("POST", orb.addr, "/api/v1/config", hdrs2.items(), b'{"tz":"UTC"}')
        ok(c5 == 401 and json.loads(b5).get("code") == "unpaired",
           "the first write after the removal answers 401 unpaired", "%d %s" % (c5, b5.strip()))
        with open(orbfile) as f:
            left = json.load(f).get("callers") or []
        ok(all(c.get("id") != row.get("id") for c in left),
           "-paired-file: the removal went back out to the file too", json.dumps(left)[:200])

        # 8. the tarball a stranger pairs from carries the auth module beside the SDK
        dist = os.path.join(tmp, "dist")
        rc, out = run([sys.executable, os.path.join(SDK_DIR, "orbsdk.py"), "dist", "-o", dist],
                      timeout=180)
        names = []
        if rc == 0:
            tar = os.path.join(dist, sorted(os.listdir(dist))[0])
            with tarfile.open(tar) as tf:
                names = [os.path.basename(n.name) for n in tf.getmembers()
                         if n.isfile()]
        ok("orbauth.py" in names and "orbsdk.py" in names,
           "dist ships orbauth.py beside orbsdk.py", out.strip()[:200])
    finally:
        orb.stop()
        shutil.rmtree(tmp, ignore_errors=True)

    for f in FAILURES:
        print("FAIL: %s" % f)
    print("host_orbsdk_pair_test: %d/%d passed" % (CHECKS[0] - len(FAILURES), CHECKS[0]))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
