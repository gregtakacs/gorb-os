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

sys.path.insert(0, str(ROOT / "tools"))
import orb_page_words  # noqa: E402  the build's own step: the page as the orb sends it
PAGE = orb_page_words.built("settings")
VECTORS = json.loads((ROOT / "tests/fixtures/k2-auth-vectors.json").read_text(encoding="utf-8"))
BLOCK = re.search(r"// ---- orbauth\.js.*?// ---- end orbauth\.js", PAGE, re.S)
# wm-design §2.1/§2.2: the two invite primitives extend OA right after the block (the K2-5
# library budget keeps them out of it); the vectors below must run through them too.
EXT = re.search(r"OA\.unwrap16 = function.*?OA\.inviteProof = function.*?\n\};\n", PAGE, re.S)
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
        # the library says its refusals in the page's words: W comes with it (words-all)
        f.write(js_fn(JS, "W") + "\n" + BLOCK.group(0) + "\n"
                + (EXT.group(0) if EXT else "")
                + "\nglobalThis.OA = OA; globalThis.cat = cat;\n" + driver_text)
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
var iv = V.invite;
want("invite.unwrap16", hx(OA.unwrap16(iv.wrapped, iv.creator_secret, iv.invite_id, iv.nonce)), iv.invite);
want("invite.proof", hx(OA.inviteProof(un(iv.invite), iv.pair_id, un(iv.pk_caller), un(iv.pk_orb), iv.name)), iv.proof);
if (hx(OA.unwrap16(iv.wrapped, iv.creator_secret, iv.invite_id, "0".repeat(32))) === iv.invite)
  fails.push("a foreign nonce must not unwrap the invite");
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


# ---- page-auth-design §5 case 28: the Open button and /#open=, run under node --------------
# v1.9.8: loadStatus words the open ask by device (devW); this driver runs as a phone (DEV below)
OPEN_FNS = ["W", "devW", "pageOpen", "withLook", "pageBox", "openAskOf", "openAsked", "pairOk", "loadStatus"]


def js_fn(js, name):
    """One top-level function's text out of the page's script, by brace matching."""
    i = js.find("function %s(" % name)
    if i < 0:
        return None
    k = js.find("{", i)
    depth = 0
    for j in range(k, len(js)):
        if js[j] == "{":
            depth += 1
        elif js[j] == "}":
            depth -= 1
            if depth == 0:
                return js[i:j + 1]
    return None


OPEN_DRIVER = r"""
var LOG = [], ANS = null, LOOK = "dark", WIN = null, BLOCK_POPUP = false, PAIRED = null;
var DEV = "phone";        // v1.9.8: the page's own device detection, as on a phone
function rec(x) { LOG.push(x); }
var location = { hash: "", pathname: "/", search: "", replace: function (u) { rec(["replace", u]); },
                 assign: function (u) { rec(["assign", u]); } };
var history = { replaceState: function (a, b, u) { rec(["replaceState", u]); } };
var window = { open: function (u, t) {
  rec(["open", u, t, LOG.filter(function (e) { return e[0] === "call"; }).length]);
  if (BLOCK_POPUP) return null;
  WIN = { opener: "the orb page", closed: false, location: { replace: function (u2) { rec(["w.replace", u2]); } },
          close: function () { WIN.closed = true; rec(["w.close"]); } };
  return WIN; } };
var document = { title: "", documentElement: { getAttribute: function () { return LOOK; } } };
function lookNow() { return LOOK === "light" || LOOK === "dark" ? LOOK : "system"; }
function call(url, opt) { rec(["call", url, opt && opt.method, opt && opt.headers && opt.headers["Content-Type"],
                               opt && opt.body]); return ANS(url); }
function el(tag, cls, text) { return { tag: tag, cls: cls, textContent: text || "", kids: [],
  appendChild: function (c) { this.kids.push(c); }, insertBefore: function (c) { this.kids.unshift(c); } }; }
function say(m, text, bad) { if (m) { m.textContent = text; m.bad = !!bad; } rec(["say", text, !!bad]); }
var TITLES = { gallery: "Gallery" }, PANES = [], PANE = 0;
function holdsPhotos(slug) { return slug === "gallery"; }   /* §71: the page's own, from the apps list */
function fit() { }
function fail(e) { rec(["fail", e.message]); }
function pairedRun() { rec(["pairedRun"]); return Promise.resolve(null); }
function authView(m) { rec(["authView", m]); }
function pairStore(p) { rec(["pairStore"]); }
function pairBack() { }
function homeTip() { }
function clockSync() { }
function pairRecall() { return PAIRED; }
var pairMsg = el("div"), pairFlow = 0, CUR = null, ORB_NEEDS = false, HOSTED = false, STATUS_MAC = "aa", NAME = "";   // a phone: om-settings §7
function $(id) { return el("div"); }
var OPEN_ASK = null;
__FNS__
var URL_OK = "/apps/gallery/0123456789abcdef0123456789abcdef/";
function ok(v) { return function () { return Promise.resolve(v); }; }
function no(msg) { return function () { var e = new Error(msg); e.orbCode = "page_closed"; return Promise.reject(e); }; }
function tick() { return new Promise(function (r) { setTimeout(r, 0); }); }
function fresh() { LOG = []; WIN = null; BLOCK_POPUP = false; LOOK = "dark"; }
function clickOpen() { var p = { slug: "gallery", pane: el("div") }; pageBox(p, "/apps/gallery/");
  var box = p.pane.kids[0]; var btn = box.kids.filter(function (k) { return k.tag === "button"; })[0];
  var msg = box.kids.filter(function (k) { return k.cls === "msg"; })[0]; btn.onclick(); return msg; }
var R = {};
(async function () {
  fresh(); ANS = ok({ url: URL_OK, idle_s: 1800, max_s: 43200 });
  clickOpen(); R.sync = LOG.slice(); await tick(); await tick(); R.ok = LOG.slice(); R.opener = WIN.opener;
  fresh(); LOOK = "system"; ANS = ok({ url: URL_OK }); clickOpen(); await tick(); await tick(); R.system = LOG.slice();
  fresh(); ANS = no("this page has closed: open the page from the orb's settings or from Orb Manager");
  var m = clickOpen(); await tick(); await tick(); R.refused = LOG.slice(); R.refusedMsg = m.textContent; R.closed = WIN.closed;
  fresh(); ANS = ok({ url: "/apps/notes/0123456789abcdef0123456789abcdef/" }); m = clickOpen(); await tick(); await tick();
  R.wrongSlug = LOG.slice(); R.wrongSlugClosed = WIN.closed;
  fresh(); ANS = ok({ url: "/apps/gallery/0123/" }); clickOpen(); await tick(); await tick(); R.badUrl = LOG.slice();
  fresh(); ANS = ok({ url: "https://evil.example/apps/gallery/0123456789abcdef0123456789abcdef/" }); clickOpen();
  await tick(); await tick(); R.foreign = LOG.slice();
  fresh(); BLOCK_POPUP = true; ANS = ok({ url: URL_OK }); clickOpen(); await tick(); await tick(); R.blocked = LOG.slice();
  R.ask = ["#open=gallery", "#open=Gallery", "#open=a/b", "#open=" + "a".repeat(24), "#open=" + "a".repeat(23),
           "#open=gallery&x=1", "#opengallery", "", "#themes"].map(openAskOf);
  fresh(); OPEN_ASK = "gallery"; ANS = ok({ url: URL_OK }); await openAsked(); R.askedPaired = LOG.slice(); R.askLeft = OPEN_ASK;
  fresh(); OPEN_ASK = "gallery"; ANS = no("this app has no page on this orb"); await openAsked(); R.askedRefused = LOG.slice();
  fresh(); OPEN_ASK = "gallery"; PAIRED = null; ORB_NEEDS = false;
  ANS = function (u) { return u === "/api/v1/status" ? Promise.resolve({ auth: 1, mac: "aa", epoch: 1, boot: "b" })
                                                   : Promise.resolve({ url: URL_OK }); };
  await loadStatus(); R.unpaired = LOG.slice(); R.unpairedMsg = pairMsg.textContent;
  fresh(); pairOk({ secret: new Uint8Array(32) }, "0011223344556677"); await tick(); await tick(); R.pairedThen = LOG.slice();
  fresh(); OPEN_ASK = null; pairOk({ secret: new Uint8Array(32) }, "0011223344556677"); await tick(); R.pairedPlain = LOG.slice();
  fresh(); OPEN_ASK = "gallery"; PAIRED = { id: "x" }; await loadStatus(); await tick(); R.pairedLoad = LOG.slice();
  console.log("OPENRES " + JSON.stringify(R));
})().catch(function (e) { console.log("DRIVER " + e.stack); process.exit(1); });
"""


def open_run(js):
    fns = []
    for n in OPEN_FNS:
        t = js_fn(js, n)
        if t is None:
            return None, "no function %s in the page" % n
        fns.append(t)
    oa = "var OA = { hex: function (u) { return Array.prototype.map.call(u, function (b) { " \
         "return (b < 16 ? '0' : '') + b.toString(16); }).join(''); } };\n"
    text = oa + OPEN_DRIVER.replace("__FNS__", "\n".join(fns))
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(text)
        path = f.name
    try:
        p = subprocess.run(["node", path], capture_output=True, text=True, timeout=60)
    finally:
        os.unlink(path)
    out = p.stdout + p.stderr
    if "OPENRES " not in out:
        return None, out[-600:]
    return json.loads(out[out.index("OPENRES ") + 8:].splitlines()[0]), ""


def open_checks(js, quiet=False):
    """Case 28's outcomes; the count of failed ones (quiet: for the mutants)."""
    R, why = open_run(js)
    bad = []

    def want(cond, name):
        if not cond:
            bad.append(name)
        if not quiet:
            ok(bool(cond), name)
    if R is None:
        want(False, "case 28: the Open driver ran under node (%s)" % why.strip()[:300])
        return len(bad)
    u = "/apps/gallery/0123456789abcdef0123456789abcdef/"
    calls = lambda log: [e for e in log if e[0] == "call"]
    want(R["sync"][:1] == [["open", "", "_blank", 0]],
         "case 28: the click opens an empty _blank window first, before any request (iOS)")
    want(R["opener"] is None, "case 28: the new window's opener is cut")
    c = calls(R["ok"])
    want(len(c) == 1 and c[0][1:] == ["/api/v1/pages/open", "POST", "application/json", '{"slug":"gallery"}'],
         "case 28: one signed POST /api/v1/pages/open {\"slug\":\"gallery\"} through call()")
    want(["w.replace", u + "#look=dark"] in R["ok"] and not any(e[0] in ("replace", "assign") for e in R["ok"]),
         "case 28: the window is sent to the session URL, with this page's colours")
    want(["w.replace", u] in R["system"], "case 28: a system look adds no #look")
    want(R["closed"] and R["refusedMsg"].startswith("this page has closed") and
         not any(e[0] == "w.replace" for e in R["refused"]),
         "case 28: a refusal closes the window and shows the orb's sentence in the row")
    for k in ("wrongSlug", "badUrl", "foreign"):
        want(["w.close"] in R[k] and not any(e[0] in ("w.replace", "replace", "assign") for e in R[k]),
             "case 28: an answer that is not this app's session URL (%s) is refused, window closed" % k)
    want(["assign", u + "#look=dark"] in R["blocked"],
         "case 28: a blocked popup sends this tab instead")
    want(R["ask"] == ["gallery", None, None, None, "a" * 23, None, None, None, None],
         "case 28: #open= takes exactly [a-z0-9_]{1,23} (%r)" % (R["ask"],))
    want(["replace", u + "#look=dark"] in R["askedPaired"] and R["askLeft"] is None and
         not any(e[0] == "open" for e in R["askedPaired"]) and len(calls(R["askedPaired"])) == 1,
         "case 28: #open= on a paired phone: one signed open, then this tab (no popup), asked once")
    want(any(e[0] == "fail" for e in R["askedRefused"]) and ["pairedRun"] in R["askedRefused"] and
         not any(e[0] == "replace" for e in R["askedRefused"]),
         "case 28: a refused #open= says so and the orb's page loads as usual")
    want(["authView", "unpaired"] in R["unpaired"] and R["unpairedMsg"] == "Pair this phone to open gallery's page."
         and not any(e[0] == "call" and e[1] == "/api/v1/pages/open" for e in R["unpaired"]),
         "case 28: #open= unpaired: the pairing screen with its one line, and no open")
    want(["replace", u + "#look=dark"] in R["pairedThen"] and ["pairedRun"] not in R["pairedThen"],
         "case 28: after the pairing it goes on to the page it came for")
    want(["pairedRun"] in R["pairedPlain"] and not any(e[0] == "replace" for e in R["pairedPlain"]),
         "case 28: a pairing with no #open= loads the orb's page as before")
    want(["replace", u + "#look=dark"] in R["pairedLoad"] and ["pairedRun"] not in R["pairedLoad"],
         "case 28: a paired load with #open= goes straight to the page")
    return len(bad)


# Each breaks one promise of case 28; open_checks must notice every one.
OPEN_MUTATIONS = [
    ("the window keeps its opener", "    if (w) w.opener = null;\n", ""),
    ("the window opens after the request", '    var w = window.open("", "_blank");\n    if (w) w.opener = null;\n    say(om, "");\n    pageOpen(p.slug).then(function (u) {',
     '    var w = null;\n    say(om, "");\n    pageOpen(p.slug).then(function (u) {\n      w = window.open("", "_blank");'),
    ("a refusal leaves the window open", "      if (w) w.close();\n", ""),
    ("any answer's url is taken", '    if (!/^\\/apps\\/[a-z0-9_]{1,23}\\/[0-9a-f]{32}\\/$/.test(u) || u.split("/")[2] !== slug)',
     "    if (!u)"),
    ("another app's session is taken", ' || u.split("/")[2] !== slug)', ")"),
    ("#open= takes any word", "var m = /^#open=([a-z0-9_]{1,23})$/.exec(h || \"\");", "var m = /^#open=(.+)$/.exec(h || \"\");"),
    ("the unpaired phone is not told why", '    if (OPEN_ASK) say(pairMsg, W("Pair this phone to open {slug}\'s page.", { slug: OPEN_ASK }));\n', ""),
    ("a paired load ignores #open=", "    if (CUR) return OPEN_ASK ? openAsked() : pairedRun();", "    if (CUR) return pairedRun();"),
    ("the pairing forgets where it was going", "  if (OPEN_ASK) openAsked();", "  if (0) openAsked();"),
    ("#open= opens a popup", "  return pageOpen(slug).then(function (u) { location.replace(withLook(u)); }",
     '  return pageOpen(slug).then(function (u) { window.open(withLook(u), "_blank"); }'),
    ("a refused #open= leaves the page blank", "    fail(e);\n    return pairedRun();", "    fail(e);\n    return null;"),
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
    open_checks(JS)

    if "--mutations" in sys.argv[1:]:
        caught = 0
        for name, old, new in OPEN_MUTATIONS:      # case 28: each must fail open_checks
            if JS.count(old) != 1:
                ok(False, "open mutation target is not unique (%d): %s" % (JS.count(old), name))
                continue
            if open_checks(JS.replace(old, new, 1), quiet=True) == 0:
                ok(False, "case 28 missed: " + name)
            else:
                caught += 1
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
        total = len(MUTATIONS) + len(OPEN_MUTATIONS)
        if fails or caught != total:
            print("FAIL %d checks" % len(fails))
            sys.exit(1)
        print("mutations: %d/%d caught" % (caught, total))   # last line, by contract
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
    # v1.9.15 (owner 2026-11-30): the SD preview moved OPEN -> READ, so the page signs it
    opens = re.search(r"var OPEN_URLS = \{([^}]*)\};", JS)
    ok(opens is not None and '"/api/v1/status"' in opens.group(1) and "/api/v1/sd/preview" not in opens.group(1)
       and 'orbFetch("/api/v1/sd/preview' in JS and 'orbRaw("/api/v1/sd/preview' not in JS,
       "status stays on the unsigned lane, the preview is signed")
    ok(bool(re.findall(r"leaflet|tile", JS, re.I)), "the map lane is present")
    b = VECTORS["bearer"]
    ok(re.fullmatch(r"Bearer orbk_[0-9a-f]{16}_[0-9a-f]{64}", b["header"]) is not None
       and "orbk_" in JS, "bearer keys travel as orbk_<id>_<secret>, as the fixture spells it")
    for sent in ["Pair this phone", "Check the orb shows the same number, then press its knob.",
                 "Try again", "Paired devices",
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

