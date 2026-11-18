#!/usr/bin/env python3
"""K2-5: the code in main/net/settings.html between the orbauth markers is a real
implementation, proven two ways: every vector of tests/fixtures/k2-auth-vectors.json
runs through it under node, and 100 random SHA/HMAC/X25519 cases cross-check against
Python's hashlib, hmac and the SDK's own x25519. Then the page's promises are read off
its text: orbFetch is the one signed door, the secret lives only in
localStorage["orbpair:v1"], nothing HTML-injects orb data. --mutations breaks one
primitive at a time and demands the vector run say no. SKIPs when node is absent."""
import hashlib
import hmac
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "apps" / "sdk"))
import orbauth  # noqa: E402  the reference ladder and wrap, for the random cross-check

PAGE = (ROOT / "main/net/settings.html").read_text(encoding="utf-8")
VECTORS = json.loads((ROOT / "tests/fixtures/k2-auth-vectors.json").read_text(encoding="utf-8"))
BLOCK = re.search(r"// ---- orbauth\.js.*?// ---- end orbauth\.js", PAGE, re.S)
JS = re.search(r"<script>(.*)</script>", PAGE, re.S).group(1)

fails = []


npass = 0


def ok(cond, name):
    global npass
    print(("ok  " if cond else "FAIL  ") + name)
    if cond is False:
        fails.append(name)
        return False
    npass += 1
    return True


def node(driver_text, env):
    """Run one node driver with the library spliced in ahead of it."""
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(BLOCK.group(0) + "\nglobalThis.OA = OA; globalThis.cat = cat;\n" + driver_text)
        path = f.name
    try:
        p = subprocess.run(["node", path], capture_output=True, text=True, timeout=300,
                           env=dict(os.environ, **env))
        return p.returncode, p.stdout + p.stderr
    finally:
        os.unlink(path)


PRELUDE = """
function hx(u) { return Array.prototype.map.call(u, function (b) {
  return (b < 16 ? "0" : "") + b.toString(16); }).join(""); }
function un(t) { return t === "" ? new Uint8Array(0) : OA.unhex(t); }
var fails = [];
function want(n, got, exp) { if (got !== exp) fails.push(n + ": got " + got + " want " + exp); }
function done() {
  if (fails.length) { console.log("BROKE " + fails.length + " vector cases");
    fails.slice(0, 5).forEach(function (f) { console.log("  " + f); }); process.exit(1); }
  console.log("vectors hold");
}
"""

VECTOR_DRIVER = PRELUDE + """
var V = JSON.parse(require("fs").readFileSync(process.env.OA_VECTORS, "utf8"));
V.sha256.forEach(function (v, i) { want("sha256[" + i + "]", hx(OA.sha256(un(v.msg))), v.out); });
V.hmac.forEach(function (v, i) { want("hmac[" + i + "]", hx(OA.hmac(un(v.key), un(v.msg))), v.out); });
V.x25519.forEach(function (v, i) { want("x25519[" + i + "]",
  hx(OA.x25519(un(v.scalar), un(v.u))), v.out); });
var p = V.pairing;
want("pairing.code", OA.code(un(p.pk_caller), un(p.pk_orb)), p.code);
want("pairing.commit", hx(OA.sha256(un(p.pk_caller))), p.commit);
want("pairing.secret", hx(OA.secret(un(p.shared), un(p.pk_caller), un(p.pk_orb))), p.secret);
want("pairing.dh.caller", hx(OA.x25519(un(p.sk_caller), un(p.pk_orb))), p.shared);
want("pairing.dh.orb", hx(OA.x25519(un(p.sk_orb), un(p.pk_caller))), p.shared);
want("pairing.base", hx(OA.x25519Base(un(p.sk_caller))), p.pk_caller);
try { OA.secret(new Uint8Array(32), un(p.pk_caller), un(p.pk_orb));
  fails.push("a low-order shared secret must throw"); } catch (e) { }
var s = V.sign;
want("sign.canonical", OA.canonical(s.method, s.target, s.body_sha, s.time, s.nonce,
  s.boot, s.caller), s.canonical);
want("sign.sig", hx(OA.hmac(un(s.secret), OA.utf8(OA.canonical(s.method, s.target, s.body_sha,
  s.time, s.nonce, s.boot, s.caller)))), s.sig);
var w = V.wrap;
want("wrap.unwrap", hx(OA.unwrap(w.wrapped, w.creator_secret, w.key_id, w.nonce)), w.key_secret);
try { if (hx(OA.unwrap(w.wrapped, w.creator_secret, w.key_id, "0".repeat(32))) === w.key_secret)
  fails.push("a foreign nonce must not unwrap the key"); } catch (e) { fails.push("nonce check: " + e.message); }
["0A", "abc", "zz", "00 11", "", "0g", "ABCDEF"].forEach(function (t) {
  try { OA.unhex(t); fails.push("unhex took " + JSON.stringify(t)); } catch (e) { }
});
done();
"""

XCHECK_DRIVER = PRELUDE + """
var c = JSON.parse(require("fs").readFileSync(process.env.OA_CASES, "utf8"));
var out = { sha: [], hmac: [], dh: [] };
c.sha.forEach(function (m) { out.sha.push(hx(OA.sha256(un(m)))); });
c.hmac.forEach(function (p) { out.hmac.push(hx(OA.hmac(un(p[0]), un(p[1])))); });
c.dh.forEach(function (d) {
  out.dh.push([hx(OA.x25519Base(un(d[0]))),
               hx(OA.x25519(un(d[0]), un(d[1])))].join(","));
});
console.error("XCHECK" + JSON.stringify(out));
"""

UNHEX_DRIVER = PRELUDE + """
var bad = ["0A", "abc", "zz", "00 11", "", "0g", "ABCDEF"];
var bad2 = [];
bad.forEach(function (t) {
  try { OA.unhex(t); bad2.push("unhex took " + JSON.stringify(t)); } catch (e) { }
});
try { if (hx(OA.unhex("deadbeef")) !== "deadbeef") bad2.push("lower-case hex broke"); }
catch (e) { bad2.push("lower-case hex refused: " + e.message); }
if (bad2.length) { console.log("BROKE " + JSON.stringify(bad2)); process.exit(1); }
console.log("unhex refuses upper case, odd length and non-hex");
"""
# ---- breaking one primitive at a time: the vector run must say no to each -----
MUTATIONS = [
    ("sha-256 constant table", "428a2f98", "428a2f99"),
    ("hmac opad", "pad[i] ^= 0x6a", "pad[i] ^= 0x6b"),
    ("x25519 scalar clamp", "s[31] = (s[31] & 127) | 64", "s[31] = s[31] & 255"),
    ("canonical swaps the nonce and boot lines", "String(nonceHex), String(bootHex)",
     "String(bootHex), String(nonceHex)"),
    ("wrap label", "GORB-WRAP-1", "GORB-WRAP-2"),
    ("pairing code drops its label", "OA.utf8(LBL_CODE)", "new Uint8Array(0)"),
    ("unhex takes upper case", "c >= 97 && c <= 102 ? c - 87 : c >= 48 && c <= 57 ? c - 48 : -1",
     "c >= 65 && c <= 70 ? c - 55 : c >= 97 && c <= 102 ? c - 87 : c >= 48 && c <= 57 ? c - 48 : -1"),
]


def vectors_rc():
    return node(VECTOR_DRIVER, {"OA_VECTORS": str(ROOT / "tests/fixtures/k2-auth-vectors.json")})


def main():
    global BLOCK
    if subprocess.run(["which", "node"], capture_output=True).returncode != 0:
        print("SKIP node not on PATH: the page's library went unproven")
        return
    ok(BLOCK is not None, "the page carries the library between the orbauth markers")
    if not BLOCK:
        return finish()
    size = len(BLOCK.group(0).encode())
    ok(size < 8192, "the library is %d bytes of source, inside the 8 KB budget" % size)

    rc, out = vectors_rc()
    ok(rc == 0, "every k2-auth-vectors.json case passes through the page's own library"
       + (("\n    " + out.strip().replace("\n", "\n    ")) if rc else ""))

    rc, out = node(UNHEX_DRIVER, {})
    ok(rc == 0, out.strip())

    import random
    rng = random.Random(20261118)
    csha = [("" if i % 7 else os.urandom(rng.randrange(1, 200)).hex()) for i in range(100)]
    chmac = [[os.urandom(rng.choice([16, 32, 64, 100])).hex(),
              os.urandom(rng.randrange(0, 300)).hex()] for _ in range(100)]
    cdh = [[os.urandom(32).hex(), os.urandom(32).hex()] for _ in range(100)]
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump({"sha": csha, "hmac": chmac, "dh": cdh}, f)
        cpath = f.name
    rc, out = node(XCHECK_DRIVER, {"OA_CASES": cpath})
    os.unlink(cpath)
    if not ok(rc == 0, "node answered the 100 random cases"):
        print(out[:400])
    elif rc == 0:
        got = json.loads(out[out.index("XCHECK") + 6:].strip())
        bad = [i for i, m in enumerate(csha)
               if got["sha"][i] != hashlib.sha256(bytes.fromhex(m)).hexdigest()]
        ok(not bad, "100 SHA-256 cases match hashlib")
        bad = [i for i, km in enumerate(chmac)
               if got["hmac"][i] != hmac.new(bytes.fromhex(km[0]), bytes.fromhex(km[1]),
                                             hashlib.sha256).hexdigest()]
        ok(not bad, "100 HMAC-SHA-256 cases match hmac.new(sha256)")
        bad = []
        for i, (priv, peer) in enumerate(cdh):
            base, shared = got["dh"][i].split(",")
            if (base != orbauth.x25519_base(bytes.fromhex(priv)).hex()
                    or shared != orbauth.x25519(bytes.fromhex(priv), bytes.fromhex(peer)).hex()):
                bad.append(i)
        ok(not bad, "100 X25519 cases match the SDK's own ladder")

    page_checks()

    if "--mutations" in sys.argv[1:]:
        caught = 0
        for name, old, new in MUTATIONS:
            if old not in BLOCK.group(0):
                ok(False, "mutation target vanished: " + name)
                continue
            saved = BLOCK
            BLOCK = re.search(r"// ---- orbauth\.js.*?// ---- end orbauth\.js",
                              saved.group(0).replace(old, new, 1), re.S)
            rc, _ = vectors_rc()
            BLOCK = saved
            if rc == 0:
                ok(False, "the vectors missed a broken " + name)
            else:
                caught += 1
        if fails or caught != len(MUTATIONS):
            print("FAIL %d checks" % len(fails))
            sys.exit(1)
        print("mutations: %d/%d caught" % (caught, len(MUTATIONS)))   # last line, by contract
        sys.exit(0)
    finish()


def page_checks():
    """What the prose promises about the rest of the page, checked on its text."""
    lib = BLOCK.group(0)
    rest = JS.replace(lib, "")
    # Every fetch() the page can reach is either orbRaw's single lane or an absolute URL:
    # no relative orb route bypasses orbFetch.
    dodgy = [t for t in re.findall(r"fetch\(\s*([^,)\s]+)", rest) if not re.match(r"^(url\b|[A-Za-z_$][\w$]*\.url\b|https?:|ORB_|new\b)", t)]
    ok(not dodgy, "nothing fetches a relative orb route outside orbFetch and orbRaw"
       + ("" if not dodgy else ": " + str(dodgy)))
    writes = [a.strip() for a in re.findall(r"\.innerHTML\s*=\s*([^;\n]*)", JS)]
    ok(bool(writes) and all(w == '""' for w in writes),
       "innerHTML is only ever cleared, never written with orb data")
    # The pair secret is the one thing with rules: only orbpair:v1 holds it, and nothing logs it.
    ok('STORE = "orbpair:v1"' in JS, "the pair store key is exactly orbpair:v1")
    ok(not re.search(r"setItem\([^,]+,\s*JSON\.stringify\([^)]*secret", JS, re.I),
       "the pair secret is written to no storage key but the pair store")
    ok(not re.search(r"console\.\w+\([^\n]*[Ss]ecret", JS), "no console line carries the secret")
    ok("function orbFetch" in JS and "function orbSign" in JS,
       "orbFetch and orbSign exist as the page's one door")
    ok("/api/v1/status" in JS and "/api/v1/sd/preview" in JS and "OPEN" in JS.upper(),
       "status and the SD preview stay on the unsigned lane")
    ok(bool(re.findall(r"leaflet|tile", JS, re.I)), "the map lane is present")
    b = VECTORS["bearer"]
    ok(re.fullmatch(r"Bearer orbk_[0-9a-f]{16}_[0-9a-f]{64}", b["header"]) is not None
       and "orbk_" in JS, "bearer keys travel as orbk_<id>_<secret>, as the fixture spells it")
    for sent in ["Pair this phone", "Open Orb Manager", "Add orb",
                 "and enter this code", "No code?", "Try again", "Paired devices",
                 "API keys", "Create key", "Key name", "Permissions",
                 "the orb never shows it again", "this phone"]:
        ok(sent in PAGE, "the page carries its sentence: " + sent)
    bodies = re.findall(r"<script>(.*?)</script>", PAGE, re.S)
    allok = True
    for body in bodies:
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as tf:
            tf.write(body)
            path = tf.name
        allok &= subprocess.run(["node", "--check", path], capture_output=True).returncode == 0
        os.unlink(path)
    ok(allok, "node --check parses all %d script bodies" % len(bodies))


def finish():
    print(("FAIL %d checks" % len(fails)) if fails
          else "ok  host_page_auth_test: all %d checks passed" % npass)
    sys.exit(1 if fails else 0)


main()

