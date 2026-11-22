#!/usr/bin/env python3
"""sdw-design §2: the setup page's "Erase SD card", driven for real.

    python3 tools/host_setup_page_test.py

HTML_LANDING (main/net/orb_net.c) is rebuilt the way the compiler concatenates it, and its whole
<script> runs under node against a small stub DOM, test-owned timers and a mock orb that records
every request. Each scenario re-runs the script from a fresh scope and clicks the button. Checked:
the copy verbatim; the ask is a JSON POST with {"confirm":"ERASE"}; the waiting, confirmed,
declined, expired, busy and refused answers; the poll stopping at every ending; the button off
while a card is up and for good once Connect is pressed.

The joined page (owner, 2026-11-22 bench) is driven the same way: once the status frame says
connected, the network list and the rejoin controls are gone, the new address (and the .local
name when the frame carries one) sits in a read-only box with its own Copy, polling stops, and
only Done closes the setup network. Every copy path is run: the Clipboard API, execCommand when
the API is absent or refuses, and the fallback that selects the address box and says to copy it
by hand. A join that does not land keeps the list and says why. SKIPs (exit 0) only when node is
absent.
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
    value: "", type: "", style: {}, childNodes: [], innerHTML: "", attrs: {}, selected: 0,
    appendChild: function (c) { this.childNodes.push(c); return c; },
    removeChild: function (c) { return c; }, focus: function () {}, select: function () { this.selected++; },
    setSelectionRange: function () {}, setAttribute: function (k, v) { this.attrs[k] = v; },
    getAttribute: function (k) { return k in this.attrs ? this.attrs[k] : null; } };
}

async function scenario(name, answers, steps) {
  var BYID = new Map(), REQ = [], TIMERS = [], seq = 1, now = 0;
  var doc = {
    getElementById: function (id) { if (!BYID.has(id)) BYID.set(id, makeEl("div", id)); return BYID.get(id); },
    createElement: function (t) { var e = makeEl(t, ""); MADE.push(e); return e; }, body: makeEl("body", ""),
    execCommand: function (c) { EXEC.push(c); return !!answers.exec; } };
  var MADE = [], EXEC = [];
  var wipe = "none", door = answers.door || [200, {state: "waiting"}], sta = {state: "provisioning"};
  var joinAns = answers.join || [200, {state: "joining"}];
  function fetchMock(url, opt) {
    opt = opt || {};
    REQ.push({url: url, method: opt.method || "GET", headers: opt.headers || {}, body: opt.body});
    var st = 200, js = {};
    if (url === "/api/v1/status") js = Object.assign({}, sta, {sd: {wipe: "", wipe_card: wipe}});
    else if (url.indexOf("/api/v1/wifi/scan") === 0) js = {networks: [{ssid: "home", rssi: -50, ch: 6, open: false}]};
    else if (url === "/api/v1/wifi/join") { st = joinAns[0]; js = joinAns[1]; }
    else if (url === "/api/v1/setup/sdwipe") { st = door[0]; js = door[1]; }
    if (opt.mode === "no-cors") return Promise.resolve({ok: false, status: 0, type: "opaque"});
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
  f(doc, fetchMock, timers.setTimeout, timers.setInterval, timers.clear, timers.clear, answers.nav || {});
  await settle();
  var ctx = { el: function (id) { return doc.getElementById(id); }, req: REQ, tick: tick, settle: settle,
              setWipe: function (w) { wipe = w; }, setStatus: function (o) { sta = o; },
              made: MADE, exec: EXEC, polls: function () {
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
  // ---- the joined page (owner, 2026-11-22 bench): no network list, no rejoin, the address to copy ----
  async function joinHome(c) {
    var li = c.el("ns").childNodes[0];
    if (li) li.childNodes[0].onclick();
    c.el("pass").value = "secret";
    await c.el("go").onclick(); await c.settle();
  }
  var HOME = {state: "connected", ip: "192.168.1.57", host: "orb-8089.local"};
  function aps(c) { return c.req.filter(function (x) { return x.url.indexOf("/api/v1/wifi/ap") >= 0; }); }
  await scenario("joined: the list and the rejoin controls go, the address and its copy come", {}, async function (c) {
    c.el("done").hidden = true; c.el("hrow").hidden = true;
    await joinHome(c);
    c.setStatus(HOME); await c.tick(1600);
    ok(c.el("wifi").hidden === true, "the Wi-Fi card (list, password, Connect, Scan again) is gone");
    ok(c.el("ns").innerHTML === "", "the network list is emptied");
    ok(c.el("done").hidden === false, "the joined card shows");
    ok(c.el("addr").value === "192.168.1.57" && c.el("addr").readOnly === true,
       "the address box carries the new ip, read-only");
    ok(c.el("hst").value === "orb-8089.local" && c.el("hrow").hidden === false, "the .local name shows");
    ok(c.el("dnet").textContent === "home", "the card names the network it joined");
    ok(typeof c.el("cpa").onclick === "function" && typeof c.el("cph").onclick === "function",
       "each address has a copy button");
    ok(c.el("sdw").hidden === true, "an erase nobody asked for leaves with the list");
    var n = c.req.length; await c.tick(30000);
    ok(c.req.length === n, "no scan or status request after the join landed");
    ok(aps(c).length === 0, "the setup network stays up until Done");
  });
  await scenario("joined with no .local name: only the address", {}, async function (c) {
    c.el("hrow").hidden = true;
    await joinHome(c);
    c.setStatus({state: "connected", ip: "10.0.0.9", host: ""}); await c.tick(1600);
    ok(c.el("addr").value === "10.0.0.9", "the address shows");
    ok(c.el("hrow").hidden === true && !c.el("cph").onclick, "no name row and no second copy button");
  });
  await scenario("copy on http: execCommand lands", {exec: true}, async function (c) {
    await joinHome(c); c.setStatus(HOME); await c.tick(1600);
    var b = c.el("cpa"); b.onclick.call(b); await c.settle();
    ok(c.exec.length === 1 && c.exec[0] === "copy", "execCommand('copy') ran once");
    var ta = c.made.filter(function (e) { return e.tagName === "textarea"; });
    ok(ta.length === 1 && ta[0].value === "http://192.168.1.57" && ta[0].attrs.readonly === "",
       "the copied text is the address, from a read-only textarea (no keyboard)");
    ok(b.textContent === "Copied", "the button says Copied");
    ok(c.el("tip").textContent === "Copied. Now tap Done, then paste it in your browser." &&
       c.el("tip").className === "", "the tip says what to do next");
    ok(aps(c).length === 0, "a copy does not close the setup network");
    await c.tick(3000);
    ok(b.textContent === "Copy", "the button reads Copy again");
    var h = c.el("cph"); h.onclick.call(h); await c.settle();
    ok(c.exec.length === 2 && c.made.filter(function (e) { return e.tagName === "textarea"; })[1].value ===
       "http://orb-8089.local", "the name's button copies the name");
  });
  await scenario("copy fallback: nothing lands, the address is selected", {exec: false}, async function (c) {
    await joinHome(c); c.setStatus(HOME); await c.tick(1600);
    var b = c.el("cpa"); b.onclick.call(b); await c.settle();
    ok(c.el("addr").selected > 0, "the address box is selected for a long press");
    ok(/press and hold/.test(c.el("tip").textContent) && c.el("tip").className === "bad",
       "the page says the copy was blocked and how to copy by hand");
    ok(b.textContent !== "Copied", "the button does not claim a copy");
  });
  var wrote = [];
  await scenario("copy with the Clipboard API", {exec: false, nav: {clipboard: {writeText: function (t) {
      wrote.push(t); return Promise.resolve(); }}}}, async function (c) {
    await joinHome(c); c.setStatus(HOME); await c.tick(1600);
    var b = c.el("cpa"); b.onclick.call(b); await c.settle();
    ok(wrote.length === 1 && wrote[0] === "http://192.168.1.57", "navigator.clipboard.writeText got the address");
    ok(c.exec.length === 0, "execCommand was not needed");
    ok(b.textContent === "Copied", "the button says Copied");
  });
  await scenario("a refused Clipboard API falls back to execCommand", {exec: true, nav: {clipboard: {
      writeText: function () { return Promise.reject(new Error("NotAllowed")); }}}}, async function (c) {
    await joinHome(c); c.setStatus(HOME); await c.tick(1600);
    var b = c.el("cpa"); b.onclick.call(b); await c.settle();
    ok(c.exec.length === 1 && b.textContent === "Copied", "execCommand answered after the refusal");
  });
  await scenario("Done closes the setup network once", {}, async function (c) {
    await joinHome(c); c.setStatus(HOME); await c.tick(1600);
    c.el("fin").onclick(); await c.settle();
    var a = aps(c);
    ok(a.length === 1 && a[0].url === "/api/v1/wifi/ap" && a[0].method === "POST" &&
       JSON.parse(a[0].body).on === "off", "one POST /api/v1/wifi/ap {on:off}");
    ok(c.el("fin").disabled === true && /Closing the setup network/.test(c.el("bye").textContent),
       "Done turns off and says what happens next");
    c.el("fin").onclick(); await c.settle();
    ok(aps(c).length === 1, "a second tap sends nothing");
  });
  await scenario("an erase asked before the join keeps its answer", {}, async function (c) {
    await c.el("sdwb").onclick(); await c.settle();
    c.setWipe("confirmed"); await c.tick(1600);
    await joinHome(c); c.setStatus(HOME); await c.tick(1600);
    ok(c.el("sdw").hidden === false && c.el("sdwb").hidden === true, "the SD card keeps its line, without the button");
    ok(c.el("sdwt").textContent === SENT.set, "and still says the card will be erased");
  });
  await scenario("a join that does not land: the list stays, the reason is said", {}, async function (c) {
    c.el("done").hidden = true;
    await joinHome(c);
    c.setStatus({state: "joining", assoc_fails: 2, wifi_reason: 15, wifi_reason_name: "wrong-key"});
    await c.tick(1600);
    var t = c.el("state").textContent;
    ok(c.el("state").className === "bad" && /attempt 2, wrong-key/.test(t) && /home/.test(t), "the failure is said, with its reason");
    ok(c.el("wifi").hidden === false && c.el("done").hidden === true, "the list and Connect stay for another try");
  });
  await scenario("the orb refuses the join", {join: [400, {error: "ssid"}]}, async function (c) {
    await joinHome(c);
    ok(c.el("state").textContent === "join rejected: ssid" && c.el("state").className === "bad",
       "a refusal is said, with its reason");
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
    for need in ("id=sdwb>Erase SD card</button>", "id=sdwt", "id=addr readonly", "id=cpa>Copy</button>"):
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
