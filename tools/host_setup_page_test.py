#!/usr/bin/env python3
"""sdw-design §2: the setup page's "Erase SD card", driven for real.

    python3 tools/host_setup_page_test.py

HTML_LANDING (main/net/orb_net.c) is rebuilt the way the compiler concatenates it, and its whole
<script> runs under node against a small stub DOM, test-owned timers and a mock orb that records
every request. Each scenario re-runs the script from a fresh scope and clicks the button. Checked:
the copy verbatim; the ask is a JSON POST with {"confirm":"ERASE"}; the waiting, confirmed,
declined, expired, busy and refused answers; the poll stopping at every ending; the button off
while a card is up and for good once Connect is pressed. SKIPs (exit 0) only when node is absent.
"""
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NET = open(os.path.join(ROOT, "main", "net", "orb_net.c"), encoding="utf-8").read()

SENT = {
    "intro": "Erase everything on the orb's SD card, including files from other firmware. Apps you've installed stay.",
    "wait": "Press the knob on the orb to erase the card. Turn the knob to keep it.",
    "set": "The card will be erased when the orb restarts.",
    "kept": "Kept: the card will not be erased.",
    "lapsed": "No answer on the orb: the card will not be erased.",
    "failed": "Couldn't save the erase: nothing will be erased.",
}


def landing():
    m = re.search(r"static const char HTML_LANDING\[\] =(.*?);\s*\n", NET, re.S)
    if not m:
        sys.exit("FAIL HTML_LANDING not found in orb_net.c")
    frags, in_c = [], False
    for line in m.group(1).split("\n"):
        t = line.strip()
        if not t:
            continue
        if in_c:
            in_c = "*/" not in t
            continue
        if t.startswith("/*"):
            in_c = "*/" not in t
            continue
        if t.startswith("//"):
            continue
        if not re.fullmatch(r'"(?:[^"\\]|\\.)*";?', t):
            sys.exit("FAIL HTML_LANDING line is not a whole C string fragment: %r" % t[:60])
        frags.append(re.fullmatch(r'"((?:[^"\\]|\\.)*)";?', t).group(1))
    page = "".join(ast.literal_eval('"' + f + '"') for f in frags)
    js = re.search(r"<script>(.*?)</script>", page, re.S)
    if not js:
        sys.exit("FAIL no <script> in HTML_LANDING")
    return page, js.group(1)


DRIVER = r"""
"use strict";
var SCRIPT = /*SCRIPT*/null, SENT = /*SENT*/null;
var fails = [], npass = 0;
function ok(c, name) { console.log((c ? "ok    " : "FAIL  ") + name); if (!c) fails.push(name); else npass++; }

function makeEl(tag, id) {
  return { tagName: tag, id: id || "", className: "", textContent: "", hidden: false, disabled: false,
    value: "", type: "", style: {}, childNodes: [], innerHTML: "",
    appendChild: function (c) { this.childNodes.push(c); return c; },
    removeChild: function (c) { return c; }, focus: function () {}, select: function () {},
    setSelectionRange: function () {} };
}

async function scenario(name, answers, steps) {
  var BYID = new Map(), REQ = [], TIMERS = [], seq = 1, now = 0;
  var doc = {
    getElementById: function (id) { if (!BYID.has(id)) BYID.set(id, makeEl("div", id)); return BYID.get(id); },
    createElement: function (t) { return makeEl(t, ""); }, body: makeEl("body", ""),
    execCommand: function () { return false; } };
  var wipe = "none", door = answers.door || [200, {state: "waiting"}];
  function fetchMock(url, opt) {
    opt = opt || {};
    REQ.push({url: url, method: opt.method || "GET", headers: opt.headers || {}, body: opt.body});
    var st = 200, js = {};
    if (url === "/api/v1/status") js = {state: "provisioning", sd: {wipe: "", wipe_card: wipe}};
    else if (url.indexOf("/api/v1/wifi/scan") === 0) js = {networks: [{ssid: "home", rssi: -50, ch: 6, open: false}]};
    else if (url === "/api/v1/wifi/join") js = {state: "joining"};
    else if (url === "/api/v1/setup/sdwipe") { st = door[0]; js = door[1]; }
    return Promise.resolve({ok: st < 400, status: st, json: function () { return Promise.resolve(js); }});
  }
  var timers = {
    setTimeout: function (fn, ms) { TIMERS.push({id: seq, fn: fn, at: now + (ms || 0), every: 0}); return seq++; },
    setInterval: function (fn, ms) { TIMERS.push({id: seq, fn: fn, at: now + ms, every: ms}); return seq++; },
    clear: function (id) { TIMERS = TIMERS.filter(function (t) { return t.id !== id; }); } };
  async function tick(ms) {
    var stop = now + ms;
    for (var g = 0; g < 500; g++) {
      var due = TIMERS.filter(function (t) { return t.at <= stop; }).sort(function (a, b) { return a.at - b.at; });
      if (!due.length) break;
      var t = due[0]; now = t.at;
      if (t.every) t.at += t.every; else TIMERS.splice(TIMERS.indexOf(t), 1);
      t.fn();
      for (var k = 0; k < 20; k++) await Promise.resolve();
    }
    now = stop;
    for (var k2 = 0; k2 < 20; k2++) await Promise.resolve();
  }
  async function settle() { for (var k = 0; k < 40; k++) await Promise.resolve(); }
  var f = new Function("document", "fetch", "setTimeout", "setInterval", "clearTimeout", "clearInterval",
                       "navigator", SCRIPT);
  f(doc, fetchMock, timers.setTimeout, timers.setInterval, timers.clear, timers.clear, {});
  await settle();
  var ctx = { el: function (id) { return doc.getElementById(id); }, req: REQ, tick: tick, settle: settle,
              setWipe: function (w) { wipe = w; }, polls: function () {
                return REQ.filter(function (r) { return r.url === "/api/v1/status"; }).length; } };
  console.log("-- " + name);
  await steps(ctx);
}

(async function () {
  await scenario("ask, then the knob says yes", {}, async function (c) {
    ok(c.el("sdwb").disabled === false, "the button starts enabled");
    await c.el("sdwb").onclick(); await c.settle();
    var r = c.req.filter(function (x) { return x.url === "/api/v1/setup/sdwipe"; });
    ok(r.length === 1 && r[0].method === "POST", "one POST to /api/v1/setup/sdwipe");
    ok(r.length === 1 && r[0].headers["Content-Type"] === "application/json", "the ask is JSON");
    ok(r.length === 1 && JSON.parse(r[0].body).confirm === "ERASE", "the ask carries confirm=ERASE");
    ok(c.el("sdwt").textContent === SENT.wait, "waiting copy verbatim");
    ok(c.el("sdwb").disabled === true, "the button is off while the card is up");
    c.setWipe("confirmed"); await c.tick(1600);
    ok(c.el("sdwt").textContent === SENT.set && c.el("sdwt").className === "ok", "confirmed copy verbatim");
    c.setWipe("declined"); await c.tick(10000);
    ok(c.el("sdwt").textContent === SENT.set, "the erase poll stops once confirmed (a later word changes nothing)");
    ok(c.el("sdwb").disabled === true, "after the yes the button stays off");
  });
  await scenario("the knob turns: kept", {}, async function (c) {
    await c.el("sdwb").onclick(); await c.settle();
    c.setWipe("declined"); await c.tick(1600);
    ok(c.el("sdwt").textContent === SENT.kept, "declined copy verbatim");
    ok(c.el("sdwb").disabled === false, "declined: the button is back");
  });
  await scenario("nobody answers: lapsed", {}, async function (c) {
    await c.el("sdwb").onclick(); await c.settle();
    c.setWipe("expired"); await c.tick(1600);
    ok(c.el("sdwt").textContent === SENT.lapsed, "expired copy verbatim");
    ok(c.el("sdwb").disabled === false, "expired: the button is back");
  });
  await scenario("the yes could not be stored: failed", {}, async function (c) {
    await c.el("sdwb").onclick(); await c.settle();
    c.setWipe("failed"); await c.tick(1600);
    ok(c.el("sdwt").textContent === SENT.failed && c.el("sdwt").className === "bad", "failed copy verbatim");
    ok(c.el("sdwt").textContent !== SENT.set, "a failed store never reads as an erase to come");
    ok(c.el("sdwb").disabled === false, "failed: the button is back");
  });
  await scenario("a card already up: busy", {door: [409, {error: "busy"}]}, async function (c) {
    await c.el("sdwb").onclick(); await c.settle();
    ok(c.el("sdwt").textContent === SENT.wait, "busy reads as the waiting card");
    c.setWipe("confirmed"); await c.tick(1600);
    ok(c.el("sdwt").textContent === SENT.set, "busy then confirmed");
  });
  await scenario("refused: not a setup boot", {door: [409, {error: "not_setup"}]}, async function (c) {
    await c.el("sdwb").onclick(); await c.settle();
    ok(c.el("sdwt").textContent === "could not ask the orb: not_setup" && c.el("sdwt").className === "bad",
       "a refusal is said, with its code");
    ok(c.el("sdwb").disabled === false, "a refusal gives the button back");
  });
  await scenario("Connect first: the erase is off for good", {}, async function (c) {
    c.el("ns").childNodes.length; // the scan list
    var li = c.el("ns").childNodes[0];
    ok(!!li, "the scan listed a network");
    if (li) li.childNodes[0].onclick();
    c.el("pass").value = "secret";
    await c.el("go").onclick(); await c.settle();
    ok(c.el("sdwb").disabled === true, "Connect turns the erase button off");
    await c.el("sdwb").onclick(); await c.settle();
    // a click on a disabled button cannot happen in a browser; the handler still ran here, and
    // a declined answer must not turn it back on after Connect
    c.setWipe("declined"); await c.tick(1600);
    ok(c.el("sdwb").disabled === true, "after Connect a decline does not give the button back");
  });
  console.log(fails.length ? "FAILED " + fails.length + " of " + (npass + fails.length)
                           : "ok " + npass + "/" + npass + " setup-page erase checks");
  process.exit(fails.length ? 1 : 0);
})();
"""


def main():
    page, js = landing()
    rc = 0
    for k, s in SENT.items():
        if k == "intro" and s not in page:
            print("FAIL the page's intro copy changed: %r" % s); rc = 1
    for need in ("<button id=sdwb>Erase SD card</button>", "id=sdwt"):
        if need not in page:
            print("FAIL the page is missing %r" % need); rc = 1
    node = shutil.which("node")
    if not node:
        print("SKIP  setup-page erase flow (no node)")
        return rc
    tmp = tempfile.mkdtemp()
    try:
        drv = DRIVER.replace("/*SCRIPT*/null", json.dumps(js)).replace("/*SENT*/null", json.dumps(SENT))
        p = os.path.join(tmp, "d.js")
        open(p, "w").write(drv)
        r = subprocess.run([node, p], capture_output=True, text=True, timeout=120)
        sys.stdout.write(r.stdout)
        if r.returncode != 0:
            sys.stdout.write(r.stderr[-2000:])
            rc = 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return rc


if __name__ == "__main__":
    sys.exit(main())
