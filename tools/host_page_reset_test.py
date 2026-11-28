#!/usr/bin/env python3
"""K2b-4: the orb page's Factory reset flow (docs/specs/k2b-design.md §6), driven for real.

    python3 tools/host_page_reset_test.py

The page's whole <script> runs under node against a small stub DOM, a Map-backed
localStorage, a test-driven setTimeout and a mock orb that records every request
(path, host, method, body, signing headers). Each scenario re-runs the script from a
fresh page scope (new Function) over a fresh set of stubs, clicks the rs button and
advances the fake clock; the mock answers the three RESET doors from a per-scenario
script. Checked: the §6 copy verbatim, the button's states, that polls stop at every
ending, that a resetting answer forgets the pairing, the two §5 sentences, and that no
request ever goes to an mDNS name. SKIPs (exit 0) only when node is absent.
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
sys.path.insert(0, str(ROOT / "tools"))
import orb_page_words  # noqa: E402  the build's own step: the page as the orb sends it
PAGE = orb_page_words.built("settings")

# The k2b-design copy, verbatim: §6 steps 1-6 and §5's two sentences, plus the two
# refusal sentences (k2b §4) the mock answers with.
SENT = {
    "step1": "Press the knob on the orb to erase it. Turn the knob to cancel.",
    "step2": "Cancelled. Nothing was erased.",
    "step3": "The orb is erasing itself and restarting. Set it up again from its own Wi-Fi hotspot, then pair this phone again.",
    "step4": "Cancelled on the orb, or no answer in two minutes. Nothing was erased.",
    "step6": "The orb stopped answering. If you pressed its knob, it is erasing itself.",
    "home": "Add this page to your home screen to open it like an app. Give the orb a fixed address in your router first: the icon and this phone's pairing belong to this address.",
    "locHint": "This phone pairs once per address. If the orb's address changed, pair again here; the old pairing can be removed on the orb in Settings, PAIRED.",
    "card_busy": "another request is waiting on the orb's screen",
    "no_reset": "that factory reset is not waiting any more",
}

DRIVER_A = r"""
"use strict";
const fs = require("fs");
var SENT = /*SENT*/null;
var SECTION_IDS = /*SECTIONS*/null;
var fails = [], npass = 0;
function ok(cond, name) {
  console.log((cond ? "ok  " : "FAIL  ") + name);
  if (!cond) fails.push(name); else npass++;
}

// ---- the stub DOM ----
var HEAD, BODY, MAIN, SECTIONS, BYID;
function makeEl(tag, id) {
  var e = {
    tagName: tag, id: id || "", className: "", textContent: "", hidden: false,
    disabled: false, checked: false, value: "", type: "", href: "", src: "", rel: "", alt: "",
    childNodes: [], parentNode: null, style: {}, open: false,
    appendChild: function (c) {
      c.parentNode = this; this.childNodes.push(c);
      // a script appended to head never "loads" here: the map kit and Leaflet fail
      // the way an offline phone's do, which is the honest answer for this test
      if (this === HEAD && c.src && typeof c.onerror === "function")
        Promise.resolve().then(function () { if (c.onerror) c.onerror(); });
      return c;
    },
    removeChild: function (c) {
      var i = this.childNodes.indexOf(c);
      if (i >= 0) this.childNodes.splice(i, 1);
      c.parentNode = null;
      return c;
    },
    insertBefore: function (c) { return this.appendChild(c); },
    setAttribute: function (k, v) { this["attr:" + k] = v; },
    getAttribute: function (k) { return this["attr:" + k] === undefined ? null : this["attr:" + k]; },
    addEventListener: function () {}, focus: function () {}, select: function () {},
    removeEventListener: function () {}, dataset: {}, scrollLeft: 0, clientWidth: 390,
    replaceWith: function (n) {
      var p = this.parentNode;
      if (p) { var i = p.childNodes.indexOf(this); if (i >= 0) { p.childNodes[i] = n; n.parentNode = p; } this.parentNode = null; }
    },
    remove: function () { if (this.parentNode) this.parentNode.removeChild(this); },
    removeAttribute: function (k) { delete this["attr:" + k]; },
    contains: function () { return false; }, scrollTo: function () {},
    getBoundingClientRect: function () { return { left: 0, top: 0, width: 390, height: 40, right: 390, bottom: 40 }; },
    getContext: function () { return null; },
    classList: { _s: new Set(), add: function (c) { this._s.add(c); }, remove: function (c) { this._s.delete(c); },
                 toggle: function (c, on) { if (on === undefined ? !this._s.has(c) : on) this._s.add(c); else this._s.delete(c); },
                 contains: function (c) { return this._s.has(c); } },
    querySelector: function () { return null; },
    querySelectorAll: function (sel) { return sel === "section" && this === MAIN ? SECTIONS.slice() : []; },
  };
  Object.defineProperty(e, "lastChild", { get: function () { return this.childNodes[this.childNodes.length - 1] || null; } });
  Object.defineProperty(e, "firstChild", { get: function () { return this.childNodes[0] || null; } });
  Object.defineProperty(e, "innerHTML", { get: function () { return ""; }, set: function (v) {
    if (v === "") { this.childNodes.forEach(function (c) { c.parentNode = null; }); this.childNodes = []; }
  } });
  return e;
}
function buildDom() {
  BYID = new Map();
  HEAD = makeEl("head", ""); BODY = makeEl("body", ""); MAIN = makeEl("main", "");
  SECTIONS = SECTION_IDS.map(function (id) {
    var e = makeEl("section", id);
    if (id) BYID.set(id, e);
    return e;
  });
}
buildDom();
globalThis.document = {
  getElementById: function (id) { if (!BYID.has(id)) BYID.set(id, makeEl("div", id)); return BYID.get(id); },
  querySelector: function (sel) { return sel === "main" ? MAIN : null; },
  createElement: function (tag) { return makeEl(tag, ""); },
  createTextNode: function (t) { return { nodeType: 3, textContent: String(t) }; },
  get head() { return HEAD; },
  get body() { return BODY; },
  title: "",
};
globalThis.window = globalThis;
globalThis.confirm = function () { return true; };
// The two-tab page (owner, 2026-11-21) asks a little more of the browser: listeners on the
// window and the document, the address's history, the colour scheme, and an element's classes.
globalThis.addEventListener = function () {};
globalThis.removeEventListener = function () {};
document.addEventListener = function () {};
document.querySelectorAll = function () { return []; };
document.documentElement = makeEl("html", "");
globalThis.history = { replaceState: function () {} };
globalThis.matchMedia = function () { return { matches: false, addEventListener: function () {}, addListener: function () {} }; };
"""

DRIVER_B = r"""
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
                        protocol: "http:", hostname: "192.168.2.34", port: "", pathname: "/", search: "" };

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
  for (var guard = 0; guard < 400; guard++) {
    var due = TIMERS.filter(function (t) { return t.at <= stop; }).sort(function (a, b) { return a.at - b.at; });
    if (!due.length) break;
    var t = due[0];
    TIMERS.splice(TIMERS.indexOf(t), 1);
    tnow = Math.max(tnow, t.at);
    t.fn();
  }
  tnow = stop;
}
async function flush(n) { for (var i = 0; i < (n || 600); i++) await Promise.resolve(); }

// ---- the mock orb: records every request, answers the RESET doors from a script ----
var REQ, FACTORY_Q, WAIT_Q, CANCEL_Q, NET_FAIL;
var ANSWERS = {
  "/api/v1/status": { name: "Gold", fw: "1.2.3-k2b", ip: "192.168.2.34", mac: "aabbccddeeff",
                      state: "connected", rssi: -55, epoch: 1780000000, boot: "b007cafe", auth: 1,
                      keys: true },   // v1.9.8: an orb with the API-key switch on, so the key form is drawn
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
  var u = new URL(String(url), "http://192.168.2.34/");
  var o = opt || {};
  var method = String(o.method || "GET").toUpperCase();
  var body = "";
  if (o.body !== undefined && o.body !== null)
    body = (o.body instanceof Uint8Array) ? Buffer.from(o.body).toString("utf8") : String(o.body);
  var headers = {}, src = o.headers || {};
  Object.keys(src).forEach(function (k) { headers[k] = src[k]; });
  REQ.push({ path: u.pathname, host: u.hostname, method: method, body: body,
             sig: !!headers["X-Orb-Sig"], caller: headers["X-Orb-Caller"] || "" });
  if (NET_FAIL[u.pathname]) return Promise.reject(new TypeError("network failure (mock)"));
  var q = u.pathname === "/api/v1/factory" ? FACTORY_Q
        : u.pathname === "/api/v1/factory/wait" ? WAIT_Q
        : u.pathname === "/api/v1/factory/cancel" ? CANCEL_Q : null;
  if (q) {
    if (!q.length) return Promise.resolve(mkResp(599, JSON.stringify({ error: "off-scenario request to " + u.pathname })));
    var a = q.shift();
    return Promise.resolve(mkResp(a.status, JSON.stringify(a.json)));
  }
  var d = ANSWERS[u.pathname];
  return Promise.resolve(mkResp(200, JSON.stringify(d === undefined ? {} : d)));
};

var PAGE_SRC = fs.readFileSync(process.env.ORB_PAGE_JS, "utf8");
function recReq(url, opt) {              // log a held request the way the mock's fetch would
  var u = new URL(String(url), "http://192.168.2.34/"), o = opt || {}, src = o.headers || {};
  REQ.push({ path: u.pathname, host: u.hostname, method: String(o.method || "GET").toUpperCase(),
             body: o.body === undefined || o.body === null ? "" : String(o.body),
             sig: !!src["X-Orb-Sig"], caller: src["X-Orb-Caller"] || "" });
}
function fresh(seedPairing) {
  REQ = []; FACTORY_Q = []; WAIT_Q = []; CANCEL_Q = []; NET_FAIL = {};
  TIMERS = []; tnow = 0;
  buildDom();
  LS.clear();
  if (seedPairing)
    LS.set("orbpair:v1", JSON.stringify({ id: "0123456789abcdef", secret: "11".repeat(32), mac: "aabbccddeeff" }));
  (new Function(PAGE_SRC))();          // the page's whole script, in a fresh scope
}
function boot() { return flush(6000); }               // let the page's own start-up settle
function click(rs) { rs.onclick(); }
function waits() { return REQ.filter(function (r) { return r.path === "/api/v1/factory/wait"; }); }
function reqAt(path) { return REQ.filter(function (r) { return r.path === path; }); }
"""
DRIVER_C = r"""
function collectText(node, out) {
  if (!node) return;
  if (node.textContent) out.push(node.textContent);
  (node.childNodes || []).forEach(function (c) { collectText(c, out); });
}
function jbody(o) { return JSON.stringify(o); }
process.on("unhandledRejection", function () { });   // the page's own chains are handled; assertions are direct

var RID = "deadbeefcafe0001";
async function scenarioFlow() {          // §6 steps 1-3, and the §5/§9 facts of a paired boot
  fresh(true);
  FACTORY_Q.push({ status: 200, json: { state: "confirm", reset: RID, expires: 120 } });
  for (var i = 0; i < 2; i++) WAIT_Q.push({ status: 200, json: { state: "confirm" } });
  WAIT_Q.push({ status: 200, json: { state: "resetting" } });
  await boot();
  var rs = BYID.get("rs"), m = BYID.get("rsmsg");
  ok(typeof rs.onclick === "function", "the Factory reset button carries the page's handler");
  ok(BYID.get("home").textContent === SENT.home, "homeTip says §5's sentence and nothing else");
  var kt = []; collectText(BYID.get("keysForm"), kt);
  ok(kt.indexOf(" apps") >= 0 && kt.indexOf(" control") >= 0, "the key form offers apps and control");
  click(rs);
  await flush(4000);
  var f = reqAt("/api/v1/factory");
  ok(f.length === 1 && f[0].method === "POST" && f[0].sig && f[0].caller === "0123456789abcdef",
     "the ask is one signed POST /api/v1/factory from this caller");
  ok(f.length === 1 && f[0].body === '{"confirm":"ALL"}', 'the ask body is {"confirm":"ALL"}');
  ok(m.textContent === SENT.step1, "step 1's sentence shows, verbatim");
  ok(rs.textContent === "Cancel", "the button says Cancel while the card waits");
  ok(waits().length === 1, "the page polls the wait door at once");
  var w = waits()[0];
  ok(w.method === "POST" && w.sig && w.body === jbody({ reset: RID }), "the poll carries this flow's reset id");
  runTimers(1100); await flush(4000);
  ok(waits().length === 2, "the wait poll repeats about once a second");
  ok(m.textContent === SENT.step1, "the message stays while the card waits");
  ok(LS.has("orbpair:v1"), "the pairing is kept while only confirm has been answered");
  runTimers(1100); await flush(4000);
  ok(m.textContent === SENT.step3, "step 3's sentence shows on resetting, verbatim");
  ok(rs.disabled === true, "the button is disabled once the orb is erasing");
  ok(!LS.has("orbpair:v1"), "the stored pairing was forgotten on resetting");
  var n = waits().length;
  runTimers(600000); await flush(4000);
  ok(waits().length === n, "no poll runs after the reset was confirmed");
}
async function scenarioGone() {          // §6 step 4: a 410 no_reset on a poll
  fresh(true);
  FACTORY_Q.push({ status: 200, json: { state: "confirm", reset: RID } });
  WAIT_Q.push({ status: 200, json: { state: "confirm" } });
  WAIT_Q.push({ status: 410, json: { code: "no_reset", error: SENT.no_reset } });
  await boot();
  var rs = BYID.get("rs"), m = BYID.get("rsmsg");
  click(rs);
  await flush(4000);
  runTimers(1100); await flush(4000);
  ok(m.textContent === SENT.step4, "step 4's sentence shows on the 410, verbatim");
  ok(rs.textContent === "Factory reset" && rs.disabled === false, "the button is back and enabled after the 410");
  var n = waits().length;
  runTimers(600000); await flush(4000);
  ok(waits().length === n, "polling stopped at the 410");
}
"""

DRIVER_D = r"""
async function scenarioCancel() {        // §6 step 2: this phone takes its own card off
  fresh(true);
  FACTORY_Q.push({ status: 200, json: { state: "confirm", reset: RID } });
  for (var i = 0; i < 8; i++) WAIT_Q.push({ status: 200, json: { state: "confirm" } });
  CANCEL_Q.push({ status: 200, json: { state: "cancelled" } });
  await boot();
  var rs = BYID.get("rs"), m = BYID.get("rsmsg");
  click(rs);
  await flush(4000);
  var n = waits().length;
  click(rs);                             // the button says Cancel now
  await flush(4000);
  var c = reqAt("/api/v1/factory/cancel");
  ok(c.length === 1 && c[0].method === "POST" && c[0].sig && c[0].body === jbody({ reset: RID }),
     "Cancel is one signed POST /api/v1/factory/cancel with our id");
  ok(m.textContent === SENT.step2, "step 2's sentence shows after the cancel");
  ok(rs.textContent === "Factory reset" && rs.disabled === false, "the button is back and enabled after a Cancel");
  runTimers(600000); await flush(4000);
  ok(waits().length === n, "no further wait polls after a Cancel");
}
async function scenarioBusy() {          // §6 step 5: the ask itself refused, the orb's words shown
  fresh(true);
  FACTORY_Q.push({ status: 409, json: { code: "card_busy", error: SENT.card_busy } });
  await boot();
  var rs = BYID.get("rs"), m = BYID.get("rsmsg");
  click(rs);
  await flush(4000);
  ok(m.textContent === SENT.card_busy, "a refusal shows the orb's own sentence");
  ok(rs.textContent === "Factory reset" && rs.disabled === false, "the button stays Factory reset on a refusal");
  var n = waits().length;
  runTimers(600000); await flush(4000);
  ok(waits().length === n, "a refused ask starts no polling");
}
async function scenarioNetFail() {       // §6 step 6: the orb stops answering mid-wait
  fresh(true);
  FACTORY_Q.push({ status: 200, json: { state: "confirm", reset: RID } });
  NET_FAIL["/api/v1/factory/wait"] = true;
  await boot();
  var rs = BYID.get("rs"), m = BYID.get("rsmsg");
  click(rs);
  await flush(4000);
  ok(m.textContent === SENT.step6, "step 6's sentence shows on a network failure, verbatim");
  ok(rs.textContent === "Factory reset" && rs.disabled === false, "the button is back after a network failure");
  var n = waits().length;
  runTimers(600000); await flush(4000);
  ok(waits().length === n, "a network failure stops the polling loop");
}
async function scenarioDoubleAsk() {    // a second click while the ask is in flight does nothing
  fresh(true);
  var hold = null, realF = globalThis.fetch;
  globalThis.fetch = function (url, opt) {
    if (String(url).indexOf("/api/v1/factory") >= 0 && String(url).indexOf("/api/v1/factory/") !== 0) {
      recReq(url, opt);
      return new Promise(function (res) { hold = function () {
        globalThis.fetch = realF;
        res(mkResp(200, JSON.stringify({ state: "confirm", reset: RID }))); }; });
    }
    return realF(url, opt);
  };
  await boot();
  click(BYID.get("rs"));                  // the ask rides out, unanswered
  await flush(2000);
  click(BYID.get("rs"));                  // would cancel an id never named, if routed there
  await flush(2000);
  ok(reqAt("/api/v1/factory").length === 1 && reqAt("/api/v1/factory/cancel").length === 0,
     "a click while the ask is in flight starts no second ask and no cancel of an id not yet named");
  for (var i = 0; i < 30; i++) WAIT_Q.push({ status: 410, json: { code: "no_reset", error: SENT.no_reset } });
  hold();                                 // the lone ask lands: the flow proceeds normally
  await flush(4000);
  ok(BYID.get("rs").textContent === "Factory reset" && BYID.get("rsmsg").textContent === SENT.step4,
     "the surviving ask still runs the ordinary flow");
}
async function scenarioQueued() {        // the factory requests wait their turn in the lane
  fresh(true);
  FACTORY_Q.push({ status: 200, json: { state: "confirm", reset: RID } });
  for (var i = 0; i < 30; i++) WAIT_Q.push({ status: 410, json: { code: "no_reset", error: SENT.no_reset } });
  await boot();
  var hold = null, realF = globalThis.fetch;
  globalThis.fetch = function (url, opt) {           // hold the name save unsettled
    if (String(url).indexOf("/api/v1/name") >= 0) {
      recReq(url, opt);
      return new Promise(function (res) { hold = function () { res(mkResp(200, '{"name":"Gold"}')); }; });
    }
    return realF(url, opt);
  };
  BYID.get("nm").value = "Gold";
  BYID.get("nm").onchange();                          // queues a signed POST /api/v1/name
  await flush(200);
  BYID.get("rs").onclick();
  await flush(2000);
  var mid = reqAt("/api/v1/factory").length;
  hold();
  globalThis.fetch = realF;
  await flush(4000);
  ok(mid === 0 && reqAt("/api/v1/factory").length === 1 &&
     REQ.findIndex(function (r) { return r.path === "/api/v1/name"; }) <
     REQ.findIndex(function (r) { return r.path === "/api/v1/factory"; }),
     "the ask waits behind the page's in-flight request: factory requests go through queued");
}
async function scenarioUnpaired() {      // §5: the unpaired view, and no mDNS traffic
  fresh(false);
  await boot();
  ok(BYID.get("pairSec").hidden === false, "the unpaired view shows the pair card");
  ok(BYID.get("resetSec").hidden === true, "the unpaired view hides the Factory reset section");
  ok(BYID.get("locHint").textContent === SENT.locHint, "locHint says §5's sentence, verbatim, on any hostname");
  ok(!REQ.some(function (r) { return r.host.indexOf(".local") >= 0; }), "no request went to an mDNS name");
  ok(REQ.every(function (r) { return r.host === "192.168.2.34"; }), "every request went to the address the page was opened at");
}
async function all() {
  await scenarioFlow();
  await scenarioGone();
  await scenarioCancel();
  await scenarioBusy();
  await scenarioNetFail();
  await scenarioDoubleAsk();
  await scenarioQueued();
  await scenarioUnpaired();
}
function finish() {
  if (fails.length) {
    console.log("FAIL " + fails.length + "/" + (fails.length + npass) + " node-driven checks");
    process.exit(1);
  }
  console.log("ok  all " + npass + " node-driven checks passed");
  process.exit(0);
}
all().then(finish, function (e) {
  ok(false, "the driver threw: " + (e && (e.stack || e.message) || String(e)));
  finish();
});
"""
# The integration-9 merge: since the orb's page has two tabs (owner, 2026-11-21) every settings
# section is a fold of the Settings tab, so §6's section is the Factory reset fold, right after
# the Wi-Fi fold; the pair card stands outside the tabs, ahead of them.
SEC6 = """<details class="sec" id="resetSec">
  <summary><span class="t">Factory reset</span></summary>
  <div class="body">
    <div class="row">
      <div class="lab">Erase this orb<div class="help">Erases Wi-Fi, settings, pairings and app settings. Installed apps and the card stay. The orb asks for a press of its knob before it erases anything.</div></div>
      <button class="act" id="rs" type="button">Factory reset</button>
      <div class="msg" id="rsmsg"></div>
    </div>
  </div>
</details>"""


def main():
    if shutil.which("node") is None:
        print("SKIP node not on PATH: the Factory reset flow went undriven")
        return 0
    m = re.search(r"<script>(.*?)</script>", PAGE, re.S)
    checks = {"n": 0, "bad": 0}

    def pyok(cond, name):
        checks["n"] += 1
        print(("ok  " if cond else "FAIL  ") + name)
        if not cond:
            checks["bad"] += 1

    pyok(m is not None, "the page has one script")
    ids = [mo.group(1) or "" for mo in re.finditer(r'<section[^>]*\bid="([^"]*)"', PAGE)]
    blanks = len(re.findall(r"<section>", PAGE))
    pyok(SEC6 in PAGE, "the §6 section sits in the page verbatim")
    wifi = PAGE.find('<summary><span class="t">Wi-Fi</span></summary>')
    rsec = PAGE.find('<details class="sec" id="resetSec">')
    # om-fw-design §2 OM-R2 puts the Check for updates now fold on this page, directly after Wi-Fi
    # (F4): the one fold allowed between Wi-Fi and the reset. The assertion is unchanged for any
    # other fold appearing there.
    studio = PAGE.find('<summary><span class="t">Orb Studio</span></summary>')
    pyok(0 <= wifi < rsec and PAGE.count("<details", wifi, rsec) == (1 if wifi < studio < rsec else 0),
         "the fold sits right after Wi-Fi")
    pyok(0 <= PAGE.find('<div class="pairc" id="pairSec" hidden>') < PAGE.find('id="p-settings"') < rsec,
         "the pair card stands outside the tabs, ahead of the Settings panel that holds the fold")
    pyok("Installing apps and making themes are in Orb Manager." in PAGE, "the footer sentence stays")
    pyok('var KEY_SCOPES = ["read", "settings", "themes", "apps", "control"];' in PAGE,
         "KEY_SCOPES is the five scopes")
    if not m or checks["bad"]:
        print("FAIL %d/%d host-page-reset checks" % (checks["bad"], checks["n"]))
        return 1
    with tempfile.TemporaryDirectory() as td:
        ppath = os.path.join(td, "page.js")
        dpath = os.path.join(td, "driver.js")
        with open(ppath, "w", encoding="utf-8") as f:
            f.write(m.group(1))
        driver = DRIVER_A + DRIVER_B + DRIVER_C + DRIVER_D
        driver = driver.replace("/*SENT*/null", json.dumps(SENT))
        driver = driver.replace("/*SECTIONS*/null", json.dumps([""] * blanks + ids))
        with open(dpath, "w", encoding="utf-8") as f:
            f.write(driver)
        p = subprocess.run(["node", dpath], capture_output=True, text=True, timeout=300,
                           env=dict(os.environ, ORB_PAGE_JS=ppath))
        for line in (p.stdout + p.stderr).splitlines():
            if line.startswith("ok ") or line.startswith("FAIL"):
                checks["n"] += 1
                checks["bad"] += 0 if line.startswith("ok") else 1
                print(line)
            elif line.strip():
                print("    " + line)
        if p.returncode != 0:
            checks["bad"] += 1
    if checks["bad"]:
        print("FAIL %d/%d host-page-reset checks" % (checks["bad"], checks["n"]))
        return 1
    print("ok %d/%d host-page-reset checks" % (checks["n"], checks["n"]))
    return 0


sys.exit(main())
