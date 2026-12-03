#!/usr/bin/env python3
"""wm-design §4.2/§4.3: the Pair new device flow and the #invite= landing, driven for real.

    python3 tools/host_page_invite_test.py

Same harness as tools/host_page_wifi_test.py: the page's whole <script> runs under node
against a stub DOM (a canvas that records its pixels), a Map-backed localStorage, fake
timers and a mock orb. The mock mints with the page's own rules - the wrapped invite is
XORed under SHA-256("GORB-WRAP-1" || secret || id || the nonce the page just signed with),
so only the page's real OA.unwrap16 can read it back, which is the check itself. Checked:
the invite is drawn as a QR of this page's address with #invite= on it and lives nowhere
else - no request, no store, no DOM text; the wait polls and ends its own way at "used"
and at a 410; Close, a second press and leaving the fold all cancel at the orb; hosted,
the relay's own invite is drawn; a landing with #invite= pairs on the proof when the page
is unpaired, forgets it when it is not, and is dropped from the URL before any fetch.
SKIPs (exit 0) only when node or the built page is missing.
"""
import hashlib
import hmac
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import orb_page_words  # noqa: E402  the build's own step: the page as the orb sends it

NODE_BIN = shutil.which("node")
PAGE = orb_page_words.built("settings")
WORDS = json.loads((ROOT / "main/net/words.en.json").read_text(encoding="utf-8"))


def t(key, **args):
    s = WORDS[key]["text"]
    return re.sub(r"\{([a-z]+)\}", lambda m: str(args.get(m.group(1), "")), s)


INVITE = "00112233445566778899aabbccddeeff"          # the 16 bytes the mock will mint
SECRET = "11" * 32                                    # this phone's pairing secret
IID = "0123456789abcdef"                              # the invite id the orb answers with


def wrap16(invite_hex, secret_hex, id_hex, nonce_hex):
    """The orb's side, from the spec's mask (apps/sdk/orbauth.py unwrap16): XOR is its own
    inverse, so this both wraps the invite and reads the answer back for the assertions."""
    mask = hashlib.sha256(b"GORB-WRAP-1" + bytes.fromhex(secret_hex)
                          + id_hex.encode() + nonce_hex.encode()).digest()[:16]
    w = bytes.fromhex(invite_hex)
    return bytes(a ^ b for a, b in zip(w, mask)).hex()


def invite_proof(invite_hex, pair_hex, pkc_hex, pko_hex, name):
    return hmac.new(bytes.fromhex(invite_hex),
                    b"GORB-INVITE-1" + bytes.fromhex(pair_hex) + bytes.fromhex(pkc_hex)
                    + bytes.fromhex(pko_hex) + name.encode("utf-8"),
                    hashlib.sha256).hexdigest()


SENT = {"scan": t("orb.settings.invite-scan"),
        "used": t("orb.settings.invite-used", name="Ana"),
        "ended": t("orb.settings.invite-ended"),
        "pairing": t("orb.settings.invite-pairing"),
        "gone": t("orb.settings.invite-gone"),
        "bad": t("orb.settings.invite-bad"),
        "noaddr": t("orb.settings.invite-no-address")}

PASS = 0
FAILED = []


def check(cond, name):
    global PASS
    if cond:
        PASS += 1
        print("ok   %s" % name)
    else:
        FAILED.append(name)
        print("FAIL %s" % name)


def fail(msg):
    print("FAIL %s" % msg)
    sys.exit(1)

NODE = r"""
// ---- localStorage as a Map; location as the orb's IP ----
var LS = new Map();
globalThis.localStorage = {
  getItem: function (k) { return LS.has(String(k)) ? LS.get(String(k)) : null; },
  setItem: function (k, v) { LS.set(String(k), String(v)); },
  removeItem: function (k) { LS.delete(String(k)); },
  key: function (i) { var ks = Array.from(LS.keys()); return i < ks.length ? ks[i] : null; },
  get length() { return LS.size; },
};
globalThis.location = { href: "http://192.168.2.34/", origin: "http://192.168.2.34", host: "192.168.2.34",
                        protocol: "http:", hostname: "192.168.2.34", port: "", pathname: "/", search: "", hash: "" };
// v1.9.16 bench 9c: Orb Manager shows the page on its own internal host, which no phone can open
var OM_HOST = "3f9a0c1b2d4e5f60.orb-settings.local";

// ---- fake timers: the test owns the clock ----
var TIMERS = [], tnow = 0, tseq = 1;
globalThis.setTimeout = function (fn, ms) {
  var h = { id: tseq++, fn: fn, at: tnow + (Number(ms) || 0) };
  TIMERS.push(h);
  return h.id;
};
globalThis.clearTimeout = function (id) { TIMERS = TIMERS.filter(function (t) { return t.id !== id; }); };
function runTimers(ms) {
  var stop = tnow + ms;
  for (var guard = 0; guard < 900; guard++) {
    var due = TIMERS.filter(function (t) { return t.at <= stop; }).sort(function (a, b) { return a.at - b.at; });
    if (!due.length) break;
    var t = due[0];
    TIMERS.splice(TIMERS.indexOf(t), 1);
    tnow = Math.max(tnow, t.at);
    t.fn();
  }
  tnow = stop;
}

// ---- window shims ----
var CONFIRM_LOG = [], CONFIRM_ON = true;
globalThis.confirm = function (m) { CONFIRM_LOG.push(String(m)); return CONFIRM_ON; };
globalThis.alert = function (m) { CONFIRM_LOG.push("alert:" + String(m)); };
globalThis.requestAnimationFrame = function (fn) { return setTimeout(fn, 16); };
globalThis.cancelAnimationFrame = function () {};
globalThis.addEventListener = function () {};
globalThis.matchMedia = function () { return { matches: false, addEventListener: function () {}, addListener: function () {} }; };

// ---- stub DOM; a canvas that records every painted run ----
var BYID = new Map(), EL = [];
function makeEl(tag, id, text) {
  var el = {
    tagName: String(tag).toUpperCase(), _id: id, _text: (text === undefined ? "" : String(text)),
    hidden: false, disabled: false, value: "", checked: false, type: "", href: "", download: "",
    width: 0, height: 0,
    _cls: new Set(), _attrs: new Map(), _html: "", style: {}, children: [], childNodes: [], rows: [], dataset: {},
    classList: null, onclick: null, files: [], _ls: {}, _paints: [],
    addEventListener: function (type, fn, opts) {
      EL.push({ id: id, type: type, fn: fn, opts: opts });
      (this._ls[type] = this._ls[type] || []).push(fn);
      if (type === "click") el.onclick = fn;
    },
    dispatch: function (type, ev) {
      var fns = this._ls[type] || [];
      var e = ev || { type: type, target: this };
      fns.forEach((fn) => fn(e));
    },
    removeEventListener: function () {},
    setAttribute: function (k, v) {
      this._attrs.set(k, String(v));
      if (k === "id") this.id = String(v);
      if (k === "href") this.href = String(v);
      if (k === "download") this.download = String(v);
      if (k === "type") this.type = String(v);
      if (k === "disabled") this.disabled = true;
    },
    getAttribute: function (k) {
      if (k === "class") return Array.from(this._cls).join(" ");
      return this._attrs.has(k) ? this._attrs.get(k) : null;
    },
    removeAttribute: function (k) { this._attrs.delete(k); if (k === "disabled") this.disabled = false; },
    focus: function () {}, blur: function () {}, select: function () {},
    getBoundingClientRect: function () { return { top: 0, left: 0, right: 0, bottom: 0, width: 0, height: 0 }; },
    getContext: function (kind) {
      if (kind !== "2d") return null;
      return {
        fillStyle: "",
        fillRect: function (x, y, w, h) { el._paints.push([this.fillStyle, x, y, w, h]); },
      };
    },
    replaceWith: function (n) { if (n && n.id) BYID.set(n.id, n); },
    closest: function () { return null; },
    insertAdjacentHTML: function (where, html) { this._html += String(html); },
    scrollIntoView: function () {},
    click: function () { if (typeof this.onclick === "function") this.onclick({ type: "click", target: this }); },
    appendChild: function (c) { this.children.push(c); this.childNodes.push(c); if (c.tagName === "TR") this.rows.push(c); return c; },
    insertBefore: function (c) { return this.appendChild(c); },
    removeChild: function (c) {
      this.children = this.children.filter(function (x) { return x !== c; });
      this.childNodes = this.childNodes.filter(function (x) { return x !== c; });
      this.rows = this.rows.filter(function (x) { return x !== c; });
      return c;
    },
    replaceChild: function (n, old) {
      this.children = this.children.map(function (x) { return x === old ? n : x; });
      this.childNodes = this.childNodes.map(function (x) { return x === old ? n : x; });
      this.rows = this.rows.map(function (x) { return x === old ? n : x; });
      return old;
    },
  };
  el.classList = {
    add: function () { for (var i = 0; i < arguments.length; i++) el._cls.add(String(arguments[i])); },
    remove: function () { for (var i = 0; i < arguments.length; i++) el._cls.delete(String(arguments[i])); },
    contains: function (c) { return el._cls.has(String(c)); },
    toggle: function (c, force) {
      if (force === undefined) force = !el._cls.has(c);
      if (force) el._cls.add(String(c)); else el._cls.delete(String(c));
      return force;
    },
  };
  Object.defineProperty(el, "id", {
    get: function () { return el._id || ""; },
    set: function (v) { el._id = String(v); BYID.set(el._id, el); },
  });
  Object.defineProperty(el, "textContent", {
    get: function () { return el._text; },
    set: function (v) {
      el._text = String(v === undefined || v === null ? "" : v);
      el.children = []; el.childNodes = []; el.rows = [];
    },
  });
  Object.defineProperty(el, "className", { get: function () { return Array.from(el._cls).join(" "); }, set: function (v) { el._cls = new Set(String(v).split(/\s+/).filter(Boolean)); } });
  Object.defineProperty(el, "innerHTML", { get: function () { return el._html; }, set: function (v) { el._html = String(v); el.children = []; el.childNodes = []; el.rows = []; } });
  return el;
}
var document = {
  title: "",
  getElementById: function (id) { return BYID.has(id) ? BYID.get(id) : null; },
  createElement: function (t) { return makeEl(t, ""); },
  createTextNode: function (s) { return { nodeType: 3, textContent: String(s), childNodes: [] }; },
  querySelectorAll: function (sel) {
    var out = [];
    BYID.forEach(function (el) {
      if (el._cls && el._cls.has(String(sel).replace(/^\./, ""))) out.push(el);
    });
    return out;
  },
  querySelector: function (sel) { var all = this.querySelectorAll(sel); return all.length ? all[0] : null; },
  addEventListener: function () {},
};
globalThis.document = document;
document.documentElement = makeEl("html", "");
var RSTATE = [];
globalThis.history = { replaceState: function (s, tt, url) { RSTATE.push(String(url)); } };
globalThis.$ = function (id) { return BYID.get(id) || null; };

// ---- mock orb. The mint wraps the invite under the nonce THIS request carried, exactly
// as the firmware does, so the page reading it back proves the real unwrap16 ran. ----
var REQ = [], T = {}, ANSWERS = {
  "/api/v1/status": { name: "Gold", fw: "1.9.16-wm", ip: "192.168.2.34", mac: "aabbccddeeff",
                      state: "connected", rssi: -55, epoch: 1780000000, boot: "b007cafe", auth: 1,
                      keys: true, wifi: "ok" },
  "/api/v1/display": { dim: 0, timeout_s: 300 },
  "/api/v1/units": {},
  "/api/v1/sound": { volume: 40 },
  "/api/v1/home": {},
  "/api/v1/places": { places: [] },
  "/api/v1/sd": { mounted: false, themes: [] },
  "/api/v1/apps": { installed: [] },
  "/api/v1/paired": { callers: [] },
};
function mkResp(status, text) {
  return {
    status: status, ok: status >= 200 && status < 300,
    headers: { get: function () { return null; } },
    clone: function () { return mkResp(status, text); },
    text: function () { return Promise.resolve(text); },
    json: function () { return Promise.resolve(JSON.parse(text)); },
    arrayBuffer: function () { return Promise.resolve(new Uint8Array(0)); },
  };
}
function xorHex(a, b) {
  var out = "";
  for (var i = 0; i + 1 < a.length; i += 2)
    out += ("0" + (parseInt(a.substr(i, 2), 16) ^ parseInt(b.substr(i, 2), 16))
            .toString(16)).slice(-2);
  return out;
}
function orbPubHex() {
  var kp = crypto.generateKeyPairSync("x25519");
  var jwk = kp.publicKey.export({ format: "jwk" });
  return Buffer.from(jwk.x, "base64url").toString("hex");
}
function wrapMask(secretHex, idHex, nonceHex) {
  return crypto.createHash("sha256").update(Buffer.concat([
      Buffer.from("GORB-WRAP-1"), Buffer.from(secretHex, "hex"),
      Buffer.from(idHex + nonceHex, "ascii")])).digest("hex").slice(0, 32);
}
globalThis.fetch = function (url, opt) {
  var u = new URL(String(url), location.origin + "/");
  var o = opt || {};
  var method = String(o.method || "GET").toUpperCase();
  var body = "";
  if (o.body !== undefined && o.body !== null)
    body = (o.body instanceof Uint8Array) ? Buffer.from(o.body).toString("utf8") : String(o.body);
  var headers = {}, src = o.headers || {};
  Object.keys(src).forEach(function (k) { headers[k] = src[k]; });
  var rec = { path: u.pathname, search: u.search, host: u.hostname, method: method, body: body,
              sig: !!headers["X-Orb-Sig"], caller: headers["X-Orb-Caller"] || "",
              nonce: headers["X-Orb-Nonce"] || "", all: headers };
  REQ.push(rec);
  if (T.netFail) return Promise.reject(new TypeError("network failure (mock)"));
  if (u.pathname === "/api/v1/pair/invite" && method === "POST" && !T.inviteFail) {
    var id = T.iid || "__IID__", inv = T.invite || "__INVITE__";
    rec.status = 200;
    var j = (T.hostedMint) ? { id: id, invite: inv, expires: 600 }
                           : { id: id, wrapped: xorHex(inv, wrapMask(T.secret || "__SECRET__", id, rec.nonce)),
                              expires: 600 };
    return Promise.resolve(mkResp(200, JSON.stringify(j)));
  }
  if (u.pathname === "/api/v1/pair/invite" && method === "POST")
    return Promise.resolve(mkResp(T.inviteFail, JSON.stringify({ error: "invite refused (mock)" })));
  if (u.pathname === "/api/v1/pair/invite/wait") {
    var q = T.waitq || [{ status: 200, json: { state: "waiting" } }];
    if (!q.length || q[0] === null) return new Promise(function () { });
    var a = (q.length > 1) ? q.shift() : q[0];
    rec.status = a.status;
    return Promise.resolve(mkResp(a.status, JSON.stringify(a.json)));
  }
  if (u.pathname === "/api/v1/pair/invite/cancel") { rec.status = 200; return Promise.resolve(mkResp(200, "{}")); }
  if (u.pathname === "/api/v1/pair/begin" && T.begin) {
    if (T.sniff) T.sniffTxt = txt(BYID.get("pairMsg"));
    rec.status = T.begin.status;
    return Promise.resolve(mkResp(T.begin.status, JSON.stringify(T.begin.json)));
  }
  if (u.pathname === "/api/v1/pair/reveal" && T.reveal) {
    rec.status = T.reveal.status;
    return Promise.resolve(mkResp(T.reveal.status, JSON.stringify(T.reveal.json)));
  }
  var d = ANSWERS[u.pathname];
  return Promise.resolve(mkResp(200, JSON.stringify(d === undefined ? {} : d)));
};

var PAGE_SRC = fs.readFileSync(process.env.ORB_PAGE_JS, "utf8");
var QRTEXT = [];
function fresh(seedPairing, hosted, hash) {
  REQ = []; TIMERS = []; tnow = 0; CONFIRM_LOG = []; RSTATE = [];
  if (!globalThis.KEEP_T) T = {};
  BYID = new Map(); EL = [];
  buildDom();
  LS.clear();
  delete globalThis.orbHosted;
  globalThis.location.hash = hash || "";
  globalThis.location.host = globalThis.location.hostname = hosted ? OM_HOST : "192.168.2.34";
  if (hosted) globalThis.orbHosted = { v: 1 };
  globalThis.QRTEXT = QRTEXT = [];
  if (seedPairing)
    LS.set("orbpair:v1", JSON.stringify({ id: "0123456789abcdef", secret: "__SECRET__",
                                          mac: "aabbccddeeff" }));
  // the page's whole script, in a fresh scope; the QR encoder is watched for the text it drew
  (new Function(PAGE_SRC + "\n;var __enc = QR.encode; QR.encode = function (t) { globalThis.QRTEXT.push(String(t)); return __enc(t); };"))();
}
function reqAt(path) { return REQ.filter(function (r) { return r.path === path; }); }
function lastAt(path) { var r = reqAt(path); return r.length ? r[r.length - 1] : null; }
function waits() { return reqAt("/api/v1/pair/invite/wait").length; }
function cancels() { return reqAt("/api/v1/pair/invite/cancel"); }
function invMsg() { return txt(BYID.get("invMsg")); }
function boxHidden() { return BYID.get("invBox").classList.contains("hidden"); }
function paints() { return BYID.get("invQr")._paints; }
function darkPaints() { return paints().filter(function (p) { return p[0] === "#000000"; }).length; }
function jbody(o) { return JSON.stringify(o); }
function txt(n) {
  var parts = [];
  (function walk(k) {
    if (k.textContent) parts.push(k.textContent);
    (k.childNodes || []).forEach(walk);
  })(n);
  return parts.join(" ").replace(/ {2,}/g, " ").trim();
}
process.on("unhandledRejection", function (e) { console.error("UNHANDLED: " + (e && e.stack)); });
"""


def run(scenario: str) -> list[str]:
    node = ("import fs from 'fs';\nimport crypto from 'crypto';\nglobalThis.fs = fs;\n"
            "globalThis.window = globalThis;\nglobalThis.self = globalThis;\n"
            + NODE.replace("__IID__", IID).replace("__INVITE__", INVITE)
                  .replace("__SECRET__", SECRET)
            + "\nfunction buildDom() {" + BUILD_DOM + "}\n"
            + "async function micro(n) { for (let k = 0; k < (n || 400); k++) "
              "await Promise.resolve(); }\n"
            + "async function __main__() {" + scenario + "}\n"
              "__main__().then(function (o) { console.log(JSON.stringify(o)); })"
              ".catch(function (e) { console.log('DRIVER ERROR ' + (e && e.stack)); "
              "if (typeof out !== \"undefined\") console.log('PARTIAL ' + JSON.stringify(out)); "
              "process.exit(3); });\n")
    with tempfile.NamedTemporaryFile("w", suffix=".mjs", delete=False) as fh:
        fh.write(node)
        path = fh.name
    script = re.search(r"<script>(.*?)</script>", PAGE, re.S)
    if script is None:
        fail("the built page has no <script>")
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as fh:
        fh.write(script.group(1))
        ppath = fh.name
    try:
        proc = subprocess.run([NODE_BIN, path], capture_output=True, text=True, timeout=60,
                              env=dict(os.environ, ORB_PAGE_JS=ppath))
    finally:
        os.unlink(path)
        os.unlink(ppath)
    if proc.returncode != 0:
        fail("the invite flow crashed under test: " + (proc.stdout[-800:] + proc.stderr[-400:]))
    return json.loads(proc.stdout)


BUILD_DOM = """
  const body = document.createElement("body");
  [["name", "Gold"], ["ver", "1.9.16-wm"], ["netmsg", "Connected"], ["wifi", "Network: OldNet"],
   ["wip", "192.168.2.34"], ["wmsg", ""], ["wcMsg", ""], ["rpMsg", ""], ["scon", "Connected"],
   ["sdmsg", ""], ["themes", "default"], ["vrange", "38"], ["vnum", "38"], ["dmsg", ""],
   ["hmsg", ""], ["pmsg", ""], ["apmsg", ""], ["fwmsg", ""], ["net", "online"], ["hint", ""],
   ["pass", ""], ["passRow", ""], ["b64", ""], ["plist", "0"], ["sec", ""], ["pairBtn", ""],
   ["tmsg", ""], ["wifii", "No saved network"], ["pairMsg", ""], ["locHint", ""],
   ["pairHelp", ""], ["code", ""], ["pinRow", ""]]
    .forEach(([id, text]) => { const e = document.createElement("span");
                                e.id = id; e.textContent = text; body.appendChild(e); });
  for (const id of ["tabs", "pairSec", "pairedSec", "keysSec", "resetSec", "wifiSec",
                    "p-themes", "p-settings", "pairRow", "invRow", "paired"]) {
    const e = document.createElement(id === "pairSec" || id === "pairedSec" ||
        id === "keysSec" || id === "resetSec" || id === "wifiSec" ? "details" : "div");
    e.id = id; e.hidden = true; body.appendChild(e);
  }
  const pn = document.createElement("input");
  pn.id = "pairName"; pn.value = "This phone"; body.appendChild(pn);
  for (const id of ["inv", "invClose"]) {
    const e = document.createElement("button");
    e.id = id; body.appendChild(e);
  }
  for (const id of ["invBox", "invMsg"]) {
    const e = document.createElement("div");
    e.id = id; body.appendChild(e);
  }
  BYID.get("invBox").classList.add("hidden");
  const cv = document.createElement("canvas");
  cv.id = "invQr"; cv.width = 0; cv.height = 0; body.appendChild(cv);
  BYID.set("body", body);
  document.body = body;
  var re2 = /\\$\\("([\\w-]+)"\\)|getElementById\\("([\\w-]+)"\\)/g, mm;
  while ((mm = re2.exec(PAGE_SRC))) {
    var id2 = mm[1] || mm[2];
    if (!BYID.has(id2)) {
      var e2 = document.createElement("span");
      e2.id = id2; e2.classList.add("hidden"); document.body.appendChild(e2);
    }
  }
"""

# S1: press - a signed mint, the invite read back with the real unwrap16, drawn as a QR
# of this page's address, said in words, and nowhere else.
SC = """
fresh(true);
await micro();
const out = [];
$("inv").click();
await micro(3000);
const mint = lastAt("/api/v1/pair/invite");
out.push("mint: " + mint.method + " body " + mint.body + " sig " + mint.sig);
const cv = BYID.get("invQr");
out.push("canvas: " + cv.width + "x" + cv.height + " dark " + darkPaints());
out.push("said: " + invMsg());
out.push("box shown: " + boxHidden());
const leak = REQ.filter((r) => JSON.stringify(r).indexOf("__INVITE__") >= 0);
out.push("in no header: " + (leak.length === 0) + " who " +
    JSON.stringify(leak.map((r) => [r.path, r.body.slice(0, 60)])));
out.push("in no body: " + (REQ.filter((r) => r.body.indexOf("__INVITE__") >= 0).length === 0) &&
    (REQ.filter((r) => r.path.indexOf("invite=") >= 0).length === 0));
out.push("in no store: " + ![...LS.keys()].some((k) =>
    (LS.get(k) || "").indexOf("__INVITE__") >= 0));
out.push("in no DOM text: " + Array.from(BYID.values()).every((e) =>
    (e.id === "invQr" ? true : txt(e).indexOf("__INVITE__") < 0)));
out.push("waits started: " + (waits() >= 1) + " body: " + lastAt("/api/v1/pair/invite/wait").body);
out.push("qr: " + QRTEXT.join(" | "));
return out;
""".replace("__INVITE__", INVITE)
m = run(SC)
check(m[0] == "mint: POST body {} sig true",
      "the press mints through one signed empty POST: " + m[0])
check(int(m[1].split(" ")[1].split("x")[0]) >= 100 and
      int(m[1].split("x")[1].split(" ")[0]) == int(m[1].split(" ")[1].split("x")[0]) and
      int(m[1].split("dark ")[1]) > 100,
      "the invite is drawn as a real square QR, not left blank: " + m[1])
check(m[2] == "said: " + SENT["scan"], "the QR comes with its instruction: " + m[2])
check(m[3] == "box shown: false", "the invite box opens")
check(m[4].startswith("in no header: true"),
      "the invite travels in no request: " + m[4])
check(m[6] == "in no store: true", "the invite is stored nowhere")
check(m[7] == "in no DOM text: true", "the invite is never the page's text - only its pixels")
check(m[8].startswith("waits started: true body: {\"id\":\"" + IID + "\""),
      "the wait polls carry only the id: " + m[8])
check(m[9] == "qr: http://192.168.2.34/#invite=" + INVITE,
      "opened at the orb, the QR is the orb's own address with #invite=: " + m[9])

# S2: the wait ends its own way - used names the newcomer and reloads the list; a 410
# says the invite ended; neither leaves the box open or the poll running.
SC = """
fresh(true);
await micro();
const out = [];
T.waitq = [{ status: 200, json: { state: "waiting" } },
           { status: 200, json: { state: "used", name: "Ana" } }];
$("inv").click();
await micro(3000);
const w0 = waits();
runTimers(2100);
await micro(80);
out.push("used: " + invMsg());
out.push("box shut: " + boxHidden() + " canvas: " + BYID.get("invQr").width);
out.push("list reloaded: " + (reqAt("/api/v1/paired").length > 1));
runTimers(10000);
await micro(40);
out.push("polling stopped: " + (waits() === w0 + 1));
T.waitq = [{ status: 410, json: { error: "gone" } }];
$("inv").click();
await micro(3000);
out.push("gone: " + invMsg());
out.push("gone shuts: " + boxHidden());
return out;
"""
m = run(SC)
check(m[0] == "used: " + SENT["used"], "a used invite says who arrived: " + m[0])
check(m[1] == "box shut: true canvas: 0", "a used invite clears the canvas")
check(m[2] == "list reloaded: true", "the paired list reloads when one lands")
check(m[3] == "polling stopped: true", "the wait stops polling once answered")
check(m[4] == "gone: " + SENT["ended"], "a 410 is answered in its own words: " + m[4])
check(m[5] == "gone shuts: true", "a gone invite shuts the box")

# S3: Close, a second press and leaving the fold each cancel at the orb and clear
SC = """
fresh(true);
await micro();
const out = [];
$("inv").click();
await micro(3000);
$("invClose").click();
await micro(40);
out.push("closed: " + lastAt("/api/v1/pair/invite/cancel").body +
         " shut " + boxHidden() + " canvas " + BYID.get("invQr").width);
out.push("quiet after close: " + (waits() === 1));
$("inv").click();
await micro(3000);
out.push("second press mints again: " + (reqAt("/api/v1/pair/invite").length === 2));
$("pairedSec").dispatch("toggle");
await micro(40);
out.push("leaving the fold cancels: " + (cancels().length === 2) + " shut " + boxHidden());
return out;
"""
m = run(SC)
check(m[0] == 'closed: {"id":"__IID__"} shut true canvas 0'.replace("__IID__", IID),
      "Close cancels at the orb and wipes the canvas: " + m[0])
check(m[1] == "quiet after close: true", "a closed invite stops its wait poll")
check(m[2] == "second press mints again: true", "a second press replaces the old invite")
check(m[3] == "leaving the fold cancels: true shut true", "leaving the fold cancels too")

# S4: hosted - the relay answered `invite` itself; the page draws that and asks nothing else
SC = """
fresh(true, true);
await micro();
const out = [];
T.hostedMint = true;
$("inv").click();
await micro(3000);
out.push("drawn: " + (BYID.get("invQr").width > 100));
out.push("said: " + invMsg());
out.push("wait polls too: " + (waits() >= 1));
out.push("qr: " + QRTEXT.join(" | "));
return out;
"""
m = run(SC)
check(m[0] == "drawn: true", "hosted, the relay's invite is drawn as a QR too")
check(m[1] == "said: " + SENT["scan"], "hosted, the same instruction comes with it")
check(m[2] == "wait polls too: true", "hosted, the wait runs through the relay as well")
# v1.9.16 bench 9c: the hosted QR pointed at Orb Manager's internal host
check(m[3] == "qr: http://192.168.2.34/#invite=" + INVITE,
      "hosted, the QR carries the orb's LAN address from its status, never Orb Manager's own host: " + m[3])

# S4b: hosted with no address in the orb's status - nothing is minted, and the page says why
SC = """
globalThis.KEEP_T = true;
T = { hostedMint: true };
var keepStatus = ANSWERS["/api/v1/status"];
ANSWERS["/api/v1/status"] = Object.assign({}, keepStatus, { ip: "" });
fresh(true, true);
await micro();
const out = [];
$("inv").click();
await micro(3000);
out.push("minted: " + reqAt("/api/v1/pair/invite").length);
out.push("said: " + invMsg());
out.push("qr: " + QRTEXT.length + " box hidden " + boxHidden());
ANSWERS["/api/v1/status"] = keepStatus;
globalThis.KEEP_T = false;
return out;
"""
m = run(SC)
check(m[0] == "minted: 0", "hosted with no orb address, no invite is minted: " + m[0])
check(m[1] == "said: " + SENT["noaddr"], "and the page says why: " + m[1])
check(m[2] == "qr: 0 box hidden true", "and no QR is drawn: " + m[2])

# S-studio (owner ruling 2026-12-02): the Orb Studio section shows only on a linked orb, the rule
# the carousel's Studio card keeps. The element starts shown here, so hiding it is the page's act.
SC = """
const out = [];
const keepCar = ANSWERS["/api/v1/carousel"];
ANSWERS["/api/v1/carousel"] = { rotate: 0, idle: "", apps: [], order: [] };   /* the loader before Studio's */
for (const linked of [false, true]) {
  ANSWERS["/api/v1/studio"] = { linked: linked, checkin: 1, reach_on: 1, reach: "asleep" };
  fresh(true);
  BYID.get("studioSec").classList.remove("hidden");
  await micro(30000);
  out.push("linked " + linked + ": hidden " + BYID.get("studioSec").classList.contains("hidden") +
           " studio read " + (reqAt("/api/v1/studio").length > 0));
}
delete ANSWERS["/api/v1/studio"];
if (keepCar === undefined) delete ANSWERS["/api/v1/carousel"]; else ANSWERS["/api/v1/carousel"] = keepCar;
return out;
"""
m = run(SC)
check(m[0] == "linked false: hidden true studio read true",
      "an orb not linked to Orb Studio hides the Orb Studio section: " + m[0])
check(m[1] == "linked true: hidden false studio read true",
      "a linked orb shows it: " + m[1])

# S5: landing with #invite= while paired - forgotten, dropped from the URL, nothing asked
SC = """
fresh(true, false, "#invite=__INVITE__");
await micro();
const out = [];
out.push("hash dropped: " + JSON.stringify(RSTATE));
out.push("no begin: " + (reqAt("/api/v1/pair/begin").length === 0));
out.push("no reveal: " + (reqAt("/api/v1/pair/reveal").length === 0));
out.push("invite in no request: " + REQ.every((r) =>
    (r.path + r.search + r.body).indexOf("__INVITE__") < 0));
out.push("paired view runs anyway: " + (reqAt("/api/v1/paired").length >= 1));
fresh(true, false, "#invite=zz");
await micro();
out.push("malformed dropped too: " + JSON.stringify(RSTATE));
return out;
""".replace("__INVITE__", INVITE)
m = run(SC)
check(m[0] == 'hash dropped: ["/"]', "the fragment is dropped from the URL at once: " + m[0])
check(m[1] == "no begin: true" and m[2] == "no reveal: true",
      "paired at this origin, the invite is simply forgotten")
check(m[3] == "invite in no request: true", "the invite never leaves the page")
check(m[4] == "paired view runs anyway: true", "landing paired changes nothing else")
check(m[5] == 'malformed dropped too: ["/"]', "a malformed #invite= is dropped too")

# S6: landing unpaired - the pairing runs on the proof, and the proof is the real one
PKO_HEX = "e5e785484a182eae5bb787326973456ee81b3e7d2cd334d02b013f006525f300"
PKC_N = []
SC = """
fresh(false, false, "#invite=__INVITE__");
await micro();
const out = [];
out.push("said: " + txt(BYID.get("pairMsg")));
out.push("begun: " + reqAt("/api/v1/pair/begin").length);
const b = JSON.parse(lastAt("/api/v1/pair/begin").body);
out.push("begin kind: " + b.kind + " name: " + b.name + " commit: " + (b.commit.length === 64));
const rv = lastAt("/api/v1/pair/reveal");
out.push("revealed: " + (rv !== null));
const r = JSON.parse(rv.body);
out.push("reveal fields: " + Object.keys(r).sort().join(",") + " proof: " + (r.proof.length === 64));
out.push("PROOF:" + r.proof + " PUB:" + r.pub + " PAIR:" + r.pair + " NAME:" + b.name);
out.push("invite in no request: " + REQ.every((x) =>
    (x.path + x.search + x.body + JSON.stringify(x.all || {})).indexOf("__INVITE__") < 0));
out.push("stored: " + (LS.get("orbpair:v1") || "").slice(0, 40));
out.push("PKO:" + PKO);
return out;
""".replace("__INVITE__", INVITE)
T6 = {"status": 200, "json": {"pair": "0807060504030201", "orb_pub": PKO_HEX}}
T6_PRE = """
globalThis.KEEP_T = true;
var PKO = "e5e785484a182eae5bb787326973456ee81b3e7d2cd334d02b013f006525f300";
T.begin = { status: 200, json: { pair: "0807060504030201", orb_pub: PKO } };
T.sniff = true;
"""
SC6 = (SC.replace("await micro();", "\nawait micro(300);\nvar early = T.sniffTxt;", 1)
         .replace('out.push("said: " + txt(BYID.get("pairMsg")));', 'out.push("said: " + early);')
         .replace("fresh(false, false,",
                  T6_PRE + """T.reveal = { status: 200, json: { state: "paired", id: "ffffffffffffffff" } };
fresh(false, false,""", 1))
m = run(SC6)
check("said: " + SENT["pairing"] in m[0] or m[0] == "said: " + SENT["pairing"],
      "an invited phone says so as it starts: " + m[0])
check(m[1] == "begun: 1", "the landing runs begin right away")
check(m[2].startswith("begin kind: phone name: ") and m[2].endswith("commit: true"),
      "begin carries the pair card's name and a commit: " + m[2])
check(m[3] == "revealed: true", "the landing reveals on the proof, not on digits")
check(m[4].startswith("reveal fields: pair,proof,pub proof: true"),
      "the reveal carries pair, pub and a 64-hex proof and nothing of the invite: " + m[4])
pr = dict(x.split(":", 1) for x in m[5].split(" ") if ":" in x)
want = invite_proof(INVITE, pr["PAIR"], pr["PUB"], PKO_HEX, pr["NAME"])
check(pr["PROOF"] == want, "the proof is exactly what the shared invite computes (§2.2)")
check(m[6] == "invite in no request: true", "only the proof travels; the invite stays here")
check(m[7].startswith("stored: {\"id\":\"ffffffffffffffff\""),
      "a paired landing stores the pairing like the knob flow does: " + m[7])

# S7: a refused invited pairing - each code its own sentence, the plain card left in place
def refused(code, word):
    sc = """
globalThis.KEEP_T = true;
var PKO = "e5e785484a182eae5bb787326973456ee81b3e7d2cd334d02b013f006525f300";
T.begin = { status: 200, json: { pair: "0807060504030201", orb_pub: PKO } };
T.sniff = true;
T.reveal = { status: 400, json: { error: "no", code: "__CODE__" } };
fresh(false, false, "#invite=__INVITE__");
await micro(300);
const out = [];
out.push("said: " + txt(BYID.get("pairMsg")));
out.push("card stands: " + (BYID.get("pairBtn").disabled === false));
out.push("no store: " + (LS.get("orbpair:v1") === undefined));
return out;
""".replace("__INVITE__", INVITE).replace("__CODE__", code)
    out = run(sc)
    check(out[0] == "said: " + word, "a %s refusal is said in its own words: %s" % (code, out[0]))
    check(out[1] == "card stands: true" and out[2] == "no store: true",
          "a refused invite leaves the ordinary Pair this phone card alone")


refused("no_invite", SENT["gone"])
refused("bad_proof", SENT["bad"])

if __name__ == "__main__":
    if NODE_BIN is None:
        print("SKIP  node not installed - the invite flow is not exercised")
        sys.exit(0)
    if not PAGE:
        print("SKIP  built page missing")
        sys.exit(0)
    print("invite-page: %d/%d invite flow and landing checks on the page as the orb sends it"
          % (PASS, PASS + len(FAILED)))
    for name in FAILED:
        print("FAIL %s" % name)
    sys.exit(1 if FAILED else 0)
