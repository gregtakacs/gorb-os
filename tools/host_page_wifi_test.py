#!/usr/bin/env python3
"""wm-design §4.1: the settings page's Change network flow, driven for real.

    python3 tools/host_page_wifi_test.py

Same harness as tools/host_page_reset_test.py: the page's whole <script> runs under node
against a stub DOM, a Map-backed localStorage, fake timers and a mock orb that records
every request and answers the Wi-Fi doors from a per-scenario script. Checked: the fold
opens through a signed scan that polls while the door says scanning; rows draw as radios
with a lock when not open; §1.3's rule is enforced locally before any join; Try confirms,
joins signed, and polls /api/v1/wifi/try through network failures to each ending's own
sentence - joined, back, returning, lost, refused, timeout; Cancel and closing the fold
stop the flow; a first-ever join asks the lead to press the orb; a password is never
PUT or POSTed anywhere; hosted, the fold is hidden and no request of the flow's is made.
SKIPs (exit 0) only when node or the built page is missing.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NODE_BIN = shutil.which("node")
sys.path.insert(0, str(ROOT / "tools"))
import orb_page_words  # noqa: E402  the build's own step: the page as the orb sends it

PAGE = orb_page_words.built("settings")
WORDS = json.loads((ROOT / "main/net/words.en.json").read_text(encoding="utf-8"))


def t(key, **args):
    s = WORDS[key]["text"]
    return re.sub(r"\{([a-z]+)\}", lambda m: str(args.get(m.group(1), "")), s)


ARGS = {"why": "scanning", "ssid": "TestNet", "n": 30, "ip": "10.0.0.55",
        "where": "http://10.0.0.55/", "from": "OldNet"}
SENT = dict((k, t("orb.settings." + w, **ARGS)) for k, w in [
    ("scan", "wifi-scanning"), ("none", "wifi-none"), ("trying", "wifi-trying"),
    ("joined", "wifi-joined"), ("back", "wifi-back"), ("returning", "wifi-returning"),
    ("lost", "wifi-lost"), ("open_there", "wifi-open-there"),
    ("scan_failed", "wifi-scan-failed")])
SENT["scan_failed_404"] = t("orb.settings.wifi-scan-failed", why="Not found")
SENT["pwrule"] = t("orb.settings.wifi-pass-rule")
SENT["lock"] = "\U0001F512"
A2 = dict(ARGS, why="auth-fail")
A3 = dict(ARGS, why="no-answer")
SENT["back_ask"] = t("orb.settings.wifi-back", **A2)
SENT["return_ask"] = t("orb.settings.wifi-returning", **A3)
NETS = [{"ssid": "TestNet", "rssi": -50, "ch": 6, "open": False},
        {"ssid": "CafeOpen", "rssi": -70, "ch": 1, "open": True}]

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
globalThis.location = { href: "http://192.168.2.34/", origin: "http://192.168.2.34",
                        protocol: "http:", hostname: "192.168.2.34", port: "", pathname: "/", search: "", hash: "" };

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

// ---- window shims the page script wants at load ----
var CONFIRM_LOG = [], CONFIRM_ON = true;
// v1.9.17 (bench 16c F6): the page asks in its own box, never the browser's; a call of either
// browser dialog is a crash here. The box is answered as the owner would: when it opens, its
// question is logged and OK or Cancel is pressed, as CONFIRM_ON says.
globalThis.confirm = function () { throw new Error("the page called the browser's confirm()"); };
globalThis.alert = function () { throw new Error("the page called the browser's alert()"); };
function askAnswers() {
  var mask = BYID.get("askmask"), rm = mask.classList.remove;
  mask.classList.remove = function () {
    rm.apply(this, arguments);
    if (Array.prototype.indexOf.call(arguments, "hidden") < 0) return;
    CONFIRM_LOG.push(BYID.get("askh").textContent + "\n\n" + BYID.get("askb").textContent);
    Promise.resolve().then(function () { BYID.get(CONFIRM_ON ? "askok" : "askno").click(); });
  };
}
globalThis.requestAnimationFrame = function (fn) { return setTimeout(fn, 16); };
globalThis.cancelAnimationFrame = function () {};
globalThis.addEventListener = function () {};
globalThis.matchMedia = function () { return { matches: false, addEventListener: function () {}, addListener: function () {} }; };

// ---- stub DOM, built fresh for each scenario ----
var BYID = new Map(), EL = [];
function makeEl(tag, id, text) {
  var el = {
    tagName: String(tag).toUpperCase(), _id: id, _text: (text === undefined ? "" : String(text)),
    hidden: false, disabled: false, value: "", checked: false, type: "", href: "", download: "",
    scrollTop: 0, scrollHeight: 0,
    _cls: new Set(), _attrs: new Map(), _html: "", style: {}, children: [], childNodes: [], rows: [], dataset: {},
    classList: null, onclick: null, files: [], _ls: {},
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
    getContext: function () { return null; },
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
  querySelector: function (sel) {
    var all = this.querySelectorAll(sel);
    return all.length ? all[0] : null;
  },
  addEventListener: function () {},
  removeEventListener: function () {},
  contains: function () { return true; },
};
globalThis.document = document;
document.documentElement = makeEl("html", "");
var RSTATE = [];
globalThis.history = { replaceState: function (s, tt, url) { RSTATE.push(String(url)); } };

// ---- mock orb: records everything; the Wi-Fi doors answer from T ----
globalThis.$ = function (id) { return BYID.get(id) || null; };   // the driver's handle; the
                                                                   // page has its own scope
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
globalThis.fetch = function (url, opt) {
  var u = new URL(String(url), location.origin + "/");
  var o = opt || {};
  var method = String(o.method || "GET").toUpperCase();
  var body = "";
  if (o.body !== undefined && o.body !== null)
    body = (o.body instanceof Uint8Array) ? Buffer.from(o.body).toString("utf8") : String(o.body);
  var headers = {}, src = o.headers || {};
  Object.keys(src).forEach(function (k) { headers[k] = src[k]; });
  REQ.push({ path: u.pathname, search: u.search, host: u.hostname, method: method, body: body,
             sig: !!headers["X-Orb-Sig"], caller: headers["X-Orb-Caller"] || "",
             nonce: headers["X-Orb-Nonce"] || "" });
  if (T.netFail) return Promise.reject(new TypeError("network failure (mock)"));
  if (T.next404) return Promise.resolve(mkResp(404, JSON.stringify({ error: "Not found" })));
  var q = u.pathname === "/api/v1/wifi/scan" ? T.scan
        : u.pathname === "/api/v1/wifi/join" ? T.join
        : u.pathname === "/api/v1/wifi/try" ? T.tryq
        : u.pathname === "/api/v1/status" ? T.status : null;
  if (q !== null && q !== undefined) {
    if (!q.length || q[0] === null) return new Promise(function () { });   // hangs forever
    var a = (q.length > 1) ? q.shift() : q[0];
    REQ[REQ.length - 1].status = a.status;
    return Promise.resolve(mkResp(a.status, JSON.stringify(a.json)));
  }
  var d = ANSWERS[u.pathname];
  return Promise.resolve(mkResp(200, JSON.stringify(d === undefined ? {} : d)));
};

var PAGE_SRC = fs.readFileSync(process.env.ORB_PAGE_JS, "utf8");
function fresh(seedPairing, hosted, hash) {
  REQ = []; TIMERS = []; tnow = 0; CONFIRM_LOG = []; RSTATE = []; T = {};
  BYID = new Map(); EL = [];
  buildDom();
  // every other id the page names exists too, as an empty hidden span: this test is
  // about the Wi-Fi fold, and the rest of the settings page must simply not crash
  var re = /\$\("([\w-]+)"\)|getElementById\("([\w-]+)"\)/g, mm;
  while ((mm = re.exec(PAGE_SRC))) {
    var id = mm[1] || mm[2];
    if (!BYID.has(id)) {
      var e = document.createElement("span");
      e.id = id; e.classList.add("hidden"); document.body.appendChild(e);
    }
  }
  BYID.get("wcPass").type = "password";
  askAnswers();
  LS.clear();
  delete globalThis.orbHosted;
  globalThis.location.hash = hash || "";
  if (hosted) globalThis.orbHosted = { v: 1 };
  if (seedPairing)
    LS.set("orbpair:v1", JSON.stringify({ id: "0123456789abcdef", secret: "11".repeat(32),
                                          mac: "aabbccddeeff" }));
  (new Function(PAGE_SRC))();          // the page's whole script, in a fresh scope
}
function reqAt(path) { return REQ.filter(function (r) { return r.path === path; }); }
function lastAt(path) { var r = reqAt(path); return r.length ? r[r.length - 1] : null; }
function scans() { return reqAt("/api/v1/wifi/scan").length; }
function tries() { return reqAt("/api/v1/wifi/try").length; }
function msg() { return txt(BYID.get("wcMsg")); }
function pick(n) { radios()[n].click(); return radios()[n].value; }
function boxHidden() { return BYID.get("wcBox").classList.contains("hidden"); }
function listText() { return txt(BYID.get("wcList")); }
function rowTexts() {
  var out = [];
  (BYID.get("wcList").children || []).forEach(function (row) { out.push(txt(row)); });
  return out;
}
function linkAt() {
  var a = null;
  (BYID.get("wcMsg").childNodes || []).forEach(function (c) { if (c.tagName === "A") a = c; });
  return a;
}
function radios() {
  var out = [];
  (BYID.get("wcList").children || []).forEach(function (row) {
    (row.childNodes || []).forEach(function (c) { if (c.type === "radio") out.push(c); });
  });
  return out;
}
function picked() { var r = radios().filter(function (x) { return x.checked; });
                    return r.length ? r[0].value : ""; }
function clsHidden(id) { return BYID.get(id).classList.contains("hidden"); }
function jbody(o) { return JSON.stringify(o); }
function txt(n) {
  var parts = [];
  (function walk(k) {
    if (k.textContent) parts.push(k.textContent);
    (k.childNodes || []).forEach(walk);
  })(n);
  return parts.join(" ").replace(/ {2,}/g, " ").trim();
}
function press(id, key) {
  var fns = BYID.get(id)._ls["keydown"] || [];
  fns.forEach((fn) => fn({ key: key, target: BYID.get(id) }));
}
process.on("unhandledRejection", function () { });
"""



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


def run(scenario: str) -> list[str]:
    node = ("import fs from 'fs';\nglobalThis.fs = fs;\n"
            "globalThis.window = globalThis;\nglobalThis.self = globalThis;\n"
            + NODE + "\nfunction buildDom() {" + BUILD_DOM + "}\n"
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
        fail("the Change network flow crashed under test: " + (proc.stdout[-800:] + proc.stderr[-800:]))
    return json.loads(proc.stdout)


BUILD_DOM = """
  const body = document.createElement("body");
  [["name", "Gold"], ["ver", "1.9.16-wm"], ["netmsg", "Connected to OldNet"],
   ["wifi", "Network: TestNet"], ["wip", "192.168.2.34"], ["wsec", "-55 dBm"],
   ["wmsg", ""], ["wcMsg", ""], ["rpMsg", ""], ["scon", "Connected"],
   ["sdmsg", ""], ["themes", "default"], ["vrange", "38"], ["vnum", "38"],
   ["dmsg", ""], ["hmsg", ""], ["pmsg", ""], ["apmsg", ""], ["fwmsg", ""],
   ["net", "online"], ["hint", ""], ["pass", "a secret phrase"],
   ["passRow", ""], ["b64", ""], ["plist", "0"], ["sec", ""], ["pairBtn", ""],
   ["inviteMsg", ""], ["tmsg", ""], ["wifii", "No saved network"]]
    .forEach(([id, text]) => { const e = document.createElement("span");
                                e.id = id; e.textContent = text; body.appendChild(e); });
  [["wifiSec", "section"], ["wc", "section"], ["wlink", "a"],
   ["wop", "button"], ["btn", "button"], ["tbtn", "button"], ["iyes", "button"],
   ["ino", "button"], ["wsecBox", "div"], ["wsecMsg", "div"], ["wsecGo", "button"],
   ["pairNew", "button"], ["invBox", "div"], ["invPrev", "canvas"], ["invUrl", "div"],
   ["invMsg", "div"], ["invOk", "button"], ["invNo", "button"], ["wlink", "a"],
   ["wcJoin", "button"], ["wlangRow", "div"], ["wlang", "button"], ["rp", "button"]]
    .forEach(([id, tag]) => { const e = document.createElement(tag);
                              e.id = id; e.hidden = true; body.appendChild(e); });
  for (const id of ["wcBox", "wcOpen", "wcPassRow"]) {
    const e = document.createElement("div");
    e.id = id; body.appendChild(e);
  }
  for (const id of ["wcCancel", "wcRescan", "wcTry", "wcShow", "wcPass"]) {
    const e = document.createElement(id === "wcPass" ? "input" : "button");
    e.id = id; e.hidden = true; body.appendChild(e);
  }
  for (const id of ["wcBox", "wcPassRow", "wcOpen"]) BYID.get(id).classList.add("hidden");
  const passInput = document.createElement("input");
  passInput.id = "wcPass"; passInput.type = "password"; passInput.hidden = true;
  body.appendChild(passInput);
  BYID.set("body", body);
  document.body = body;
"""

# S1: the fold scans signed and fresh, polls while the orb scans, and draws a radio per network
SC = """
fresh(true);
await micro();
const out = [];
T.scan = [{ status: 200, json: { status: "scanning" } },
          { status: 200, json: { networks: __NETS__ } }];
$("wc").click();
await micro(60);
out.push("asked: " + txt($("wcList")));
out.push("scans0: " + scans());
const g = reqAt("/api/v1/wifi/scan")[0];
out.push("get: " + g.method + " sig: " + g.sig + " fresh: " + g.search);
await micro();
runTimers(1600);
await micro();
out.push("scans1: " + scans() + " pollq: " + reqAt("/api/v1/wifi/scan")[1].search);
out.push("radios: " + radios().length + " " + radios().map((r) => r.type).join(","));
out.push("rows: " + JSON.stringify(rowTexts()));
out.push("try disabled: " + $("wcTry").disabled);
out.push("pass row hidden: " + clsHidden("wcPassRow"));
pick(1);
out.push("open: row hidden " + clsHidden("wcPassRow") + " note shown " + clsHidden("wcOpen") +
         " try " + $("wcTry").disabled);
pick(0);
out.push("locked: row shown " + clsHidden("wcPassRow") + " note hidden " + clsHidden("wcOpen"));
return out;
""".replace("__NETS__", json.dumps(NETS))
m = run(SC)
check(m[0] == "asked: " + SENT["scan"], "the fold opens on its scanning promise: " + m[0])
check(m[1] == "scans0: 1", "opening the fold asks the orb once")
check(m[2] == "get: GET sig: true fresh: ?fresh=1",
      "the scan is a signed GET that demands a fresh answer: " + m[2])
check(m[3] == "scans1: 2 pollq: ", "while it says scanning the page polls, every 1.5 s")
check(m[4] == "radios: 2 radio,radio", "each network found is one radio row")
check(m[5].count(SENT["lock"]) == 1 and "TestNet " + SENT["lock"] in m[5]
      and "CafeOpen" + SENT["lock"] not in m[5],
      "rows name the network and lock the ones that are not open: " + m[5])
check(m[6] == "try disabled: true", "nothing can be tried before a choice")
check(m[7] == "pass row hidden: true", "the password row waits for a choice")
check(m[8] == "open: row hidden true note shown false try false",
      "an open network hides the password row and says why")
check(m[9] == "locked: row shown false note hidden true",
      "a locked network opens the password row")

# S2: §1.3's rule is checked before the orb is asked; the join POSTs ssid and pass signed
SC = """
fresh(true);
await micro();
const out = [];
T.scan = [{ status: 200, json: { networks: __NETS__ } }];
T.join = [{ status: 200, json: { state: "trying", ssid: "TestNet", limit_s: 30 } }];
T.tryq = [{ status: 200, json: { state: "trying", ssid: "TestNet", limit_s: 30 } }];
$("wc").click();
await micro();
pick(0);
$("wcPass").value = "abc";
$("wcTry").click();
await micro();
out.push("short: " + msg());
out.push("short asked nothing: " + (reqAt("/api/v1/wifi/join").length === 0));
out.push("short confirmed nothing: " + (CONFIRM_LOG.length === 0));
$("wcPass").value = "hunter2hunter2";
CONFIRM_ON = false;
$("wcTry").click();
await micro();
out.push("asked: " + ((CONFIRM_LOG[0] || "").indexOf("TestNet") >= 0) +
         " declined: " + (reqAt("/api/v1/wifi/join").length === 0));
CONFIRM_ON = true;
$("wcTry").click();
await micro();
const j = lastAt("/api/v1/wifi/join");
out.push("joined ask: " + j.body + "|sig " + j.sig);
out.push("waiting: " + msg());
$("wcShow").click();
out.push("shown: " + $("wcPass").type + " label: " + $("wcShow").textContent);
$("wcCancel").click();
out.push("cancel hides: " + clsHidden("wcBox") + " msg: " + JSON.stringify(msg()));
return out;
""".replace("__NETS__", json.dumps(NETS))
m = run(SC)
check(m[0] == "short: " + SENT["pwrule"],
      "a too-short password is refused in the page's own words: " + m[0])
check(m[1] == "short asked nothing: true" and m[2] == "short confirmed nothing: true",
      "a password that breaks the rule never reaches the confirm or the orb")
check(m[3] == "asked: true declined: true",
      "the change warns this device may lose the orb, and a decline sends nothing")
check('"ssid":"TestNet"' in m[4] and '"pass":"hunter2hunter2"' in m[4] and "|sig true" in m[4],
      "the join POSTs exactly ssid and pass, signed: " + m[4])
check(m[5] == "waiting: " + SENT["trying"],
      "while the orb tries, the page names the network and the window: " + m[5])
check(m[6] == "shown: text label: " + t("orb.settings.wifi-hide"),
      "the password can be shown and hidden")
check(m[7] == 'cancel hides: true msg: ""', "Cancel puts the chooser away clean")

# S3: every ending of the wait is said in its own sentence
SC = """
fresh(true);
await micro();
const out = [];
T.scan = [{ status: 200, json: { networks: __NETS__ } }];
$("wc").click();
await micro();
pick(0);
$("wcPass").value = "hunter2hunter2";
function goTry(tryq, join) {
  T.join = join;
  T.tryq = tryq;
  CONFIRM_ON = true;
  $("wcTry").click();
}
goTry([{ status: 200, json: { state: "back", ssid: "TestNet", why: "auth-fail",
                              from: "OldNet" } }],
      [{ status: 200, json: { state: "trying", ssid: "TestNet", from: "OldNet",
                             limit_s: 30 } }]);
await micro();
out.push("back: " + msg());
out.push("back stays open: " + clsHidden("wcBox") + " try: " + $("wcTry").disabled);
for (let k = 0; k < 5; k++) { runTimers(2100); await micro(20); }
goTry([{ status: 200, json: { state: "joined", ssid: "TestNet", ip: "10.0.0.55" } }],
      [{ status: 200, json: { state: "trying", ssid: "TestNet", from: "OldNet",
                             limit_s: 30 } }]);
await micro();
out.push("joined: " + msg());
out.push("link: " + (linkAt() ? linkAt().href : "none"));
for (let k = 0; k < 5; k++) { runTimers(2100); await micro(20); }
goTry([{ status: 200, json: { state: "returning", ssid: "TestNet", why: "no-answer",
                              from: "OldNet" } }],
      [{ status: 200, json: { state: "trying", ssid: "TestNet", from: "OldNet",
                             limit_s: 30 } }]);
for (let k = 0; k < 50; k++) { runTimers(2100); await micro(20); }
out.push("returning: " + msg());
goTry([{ status: 200, json: { state: "idle" } }],
      [{ status: 200, json: { state: "trying", ssid: "TestNet", from: "OldNet",
                             limit_s: 30 } }]);
for (let k = 0; k < 50; k++) { runTimers(2100); await micro(20); }
out.push("lost: " + msg());
out.push("polls every 2 s: " + (tries() > 90));
T.join = [{ status: 409, json: { error: "the orb is already trying a network" } }];
$("wcTry").click();
await micro();
out.push("refused: " + msg());
return out;
""".replace("__NETS__", json.dumps(NETS))
m = run(SC)
check(m[0] == "back: " + SENT["back_ask"], "a try the network threw back says why: " + m[0])
check(m[1] == "back stays open: false try: false",
      "after a refusal the chooser stays open for another go")
check(m[2] == "joined: " + SENT["joined"] + " " + SENT["open_there"], "the joined ending names the new network: " + m[2])
check(m[3] == "link: http://10.0.0.55/",
      "the joined ending links to the address the orb reports")
check(m[4] == "returning: " + SENT["return_ask"],
      "still wandering at the end of the window is its own sentence: " + m[4])
check(m[5] == "lost: " + SENT["lost"], "no answer at the end says the network is lost")
check(m[6] == "polls every 2 s: true", "the window is nine hundred seconds of two-second polls")
check(m[7] == "refused: the orb is already trying a network",
      "a refusal answers in the orb's own sentence")

# S4: a scan that fails, that never answers, and that finds nothing
SC = """
fresh(true);
await micro();
const out = [];
T.next404 = true;
$("wc").click();
await micro();
out.push("failed: " + msg());
out.push("failed keeps the box: " + clsHidden("wcBox"));
T.next404 = false;
T.scan = [{ status: 200, json: { status: "scanning" } }];
$("wcRescan").click();
await micro();
for (let k = 0; k < 16; k++) { runTimers(1600); await micro(20); }
out.push("timeout: " + msg() + " asks: " + (scans() === 15));
T.scan = [{ status: 200, json: { networks: [] } }];
$("wcRescan").click();
await micro();
out.push("empty: " + txt($("wcList")));
out.push("empty try: " + $("wcTry").disabled);
$("wifiSec").dispatch("toggle");
out.push("closing the fold hides it: " + clsHidden("wcBox"));
return out;
"""
m = run(SC)
check(m[0] == "failed: " + SENT["scan_failed_404"],
      "a scan the orb refuses is reported as a failed scan, not an empty one: " + m[0])
check(m[1] == "failed keeps the box: false", "a failed scan keeps the fold open for a retry")
check(m[2] == "timeout: " + SENT["scan_failed"] + " asks: true",
      "a scan that never answers gives up after twenty seconds: " + m[2])
check(m[3] == "empty: " + SENT["none"], "an empty scan answers honestly")
check(m[4] == "empty try: true", "nothing can be tried from an empty list")
check(m[5] == "closing the fold hides it: true", "closing the fold ends the flow")

# S5: hosted - the relay owns the link; the fold hides and nothing of it asks
SC = """
fresh(true, true);
await micro();
const out = [];
out.push("hidden: " + $("wifiSec").hidden);
$("wc").click();
await micro();
runTimers(4000);
await micro();
out.push("silent: " + (reqAt("/api/v1/wifi/scan").length === 0 &&
                        reqAt("/api/v1/wifi/join").length === 0 &&
                        reqAt("/api/v1/wifi/try").length === 0));
out.push("box shut: " + clsHidden("wcBox"));
return out;
"""
m = run(SC)
check(m[0] == "hidden: true", "hosted, authView hides the whole Wi-Fi fold")
check(m[1] == "silent: true", "hosted, none of the flow's code runs a request")
check(m[2] == "box shut: true", "hosted, the chooser cannot even open")

if __name__ == "__main__":
    if NODE_BIN is None:
        print("SKIP  node not installed - the Change network flow is not exercised")
        sys.exit(0)
    if not PAGE:
        print("SKIP  built page missing")
        sys.exit(0)
    print("wifi-page: %d/%d Change network flow checks on the page as the orb sends it"
          % (PASS, PASS + len(FAILED)))
    for name in FAILED:
        print("FAIL %s" % name)
    sys.exit(1 if FAILED else 0)
