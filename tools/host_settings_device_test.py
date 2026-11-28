#!/usr/bin/env python3
"""v1.9.8 (owner, 2026-11-28): the orb's own page says what it runs on, and has no API keys
section while the firmware's key switch is off.

    python3 tools/host_settings_device_test.py

A Lenovo PC paired as "this phone", and the Paired devices list said "Lenovo · this phone" over
"phone · used today". The page's whole <script> runs under node, in the stub DOM and mock orb of
tools/host_page_reset_test.py (its DRIVER_A and DRIVER_B, read out of that file, not copied), once
per browser:

  detect    userAgentData.mobile when the browser has it, else the user agent (Android, iPhone,
            iPad, Mobile, or an iPad that says Macintosh with a touch screen: a phone; anything
            else: a computer); no user agent at all: a device
  words     the pair card's heading, button, help, name and label, the six digits' line and the
            "pair to open" line say phone, computer or device to match
  begin     the pairing sends what it detected as begin's "device" (kind stays "phone")
  list      the list's "this ..." is the caller's own device, and a row's kind line says the
            record's: computer, phone, or device for a record that cannot say (an older pairing)
  keys      /api/v1/status without "keys": true (v1.9.8's default, and every older orb) shows
            no API keys section and draws no key form; "keys": true shows today's form
SKIPs (exit 0) only when node is absent.
"""
import ast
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


def harness():
    """DRIVER_A and DRIVER_B of host_page_reset_test.py, as that file defines them."""
    tree = ast.parse((ROOT / "tools" / "host_page_reset_test.py").read_text(encoding="utf-8"))
    got = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and \
                isinstance(node.targets[0], ast.Name) and node.targets[0].id in ("DRIVER_A", "DRIVER_B"):
            got[node.targets[0].id] = ast.literal_eval(node.value)
    return got["DRIVER_A"] + got["DRIVER_B"]


DRIVER = r"""
function collectText(node, out) {
  if (!node) return;
  if (node.textContent) out.push(node.textContent);
  (node.childNodes || []).forEach(function (c) { collectText(c, out); });
}
function textOf(id) { var t = []; collectText(BYID.get(id), t); return t.join(""); }
process.on("unhandledRejection", function () { });
function setNav(nav) {
  Object.defineProperty(globalThis, "navigator", { value: nav, configurable: true, writable: true });
}
var UA_WIN = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";
var UA_IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1";
var UA_ANDROID = "Mozilla/5.0 (Linux; Android 15; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36";
var UA_MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15";
var W = /*WORDS*/null;
var STATUS0 = JSON.parse(JSON.stringify(ANSWERS["/api/v1/status"]));

async function unpaired(nav, want, label) {
  setNav(nav);
  ANSWERS["/api/v1/status"] = STATUS0;
  fresh(false);
  await boot();
  var b = BYID.get("pairBtn");
  ok(BYID.get("pairHead").textContent === W["pair-this-" + want] && b.textContent === W["pair-this-" + want],
     label + ": the pair card says " + JSON.stringify(W["pair-this-" + want]) + " (got " +
     JSON.stringify([BYID.get("pairHead").textContent, b.textContent]) + ")");
  ok(BYID.get("pairHelp").textContent === W["help-" + want], label + ": the help names a " + want);
  ok(BYID.get("pairName").value === W["name-" + want] && BYID.get("pairName")["attr:aria-label"] === W["label-" + want],
     label + ": the name field and its label: " + JSON.stringify([BYID.get("pairName").value, BYID.get("pairName")["attr:aria-label"]]));
  b.onclick();
  await flush(4000);
  var begin = REQ.filter(function (r) { return r.path === "/api/v1/pair/begin"; });
  var j = begin.length ? JSON.parse(begin[0].body) : {};
  ok(begin.length === 1 && j.kind === "phone" && j.device === want,
     label + ": begin sends kind phone, device " + want + " (sent " + (begin[0] ? begin[0].body : "nothing") + ")");
}

async function openAsk(nav, want, label) {
  setNav(nav);
  location.hash = "#open=gallery";
  fresh(false);
  await boot();
  location.hash = "";
  ok(BYID.get("pairMsg").textContent === W["open-" + want],
     label + ": the open ask says " + JSON.stringify(W["open-" + want]) + " (got " + JSON.stringify(BYID.get("pairMsg").textContent) + ")");
}

async function pairedList(nav, you, label) {
  setNav(nav);
  ANSWERS["/api/v1/status"] = STATUS0;
  ANSWERS["/api/v1/paired"] = { max: 8, you: "0123456789abcdef", callers: [
    { id: "0123456789abcdef", name: "Lenovo", kind: "phone", device: "computer", created: 1, last_use: STATUS0.epoch },
    { id: "1111111122222222", name: "Pixel", kind: "phone", device: "phone", created: 1, last_use: STATUS0.epoch },
    { id: "3333333344444444", name: "Old pairing", kind: "phone", created: 1, last_use: 0 },
    { id: "5555555566666666", name: "Desk", kind: "manager", created: 1, last_use: 0 } ] };
  fresh(true);
  await boot();
  var rows = BYID.get("paired").childNodes;
  var lines = rows.map(function (r) { var t = []; collectText(r.childNodes[0], t); return t; });
  ok(rows.length === 4, label + ": four rows drawn (" + rows.length + ")");
  ok(lines[0] && lines[0][0] === "Lenovo" && lines[0][1] === W["you-" + you] && lines[0][2] === W["computer-today"],
     label + ": the caller's own row: " + JSON.stringify(lines[0]));
  ok(lines[1] && lines[1][0] === "Pixel" && lines[1][1] === W["phone-today"], label + ": a phone's row: " + JSON.stringify(lines[1]));
  ok(lines[2] && lines[2][1] === W["device-never"], label + ": a record that cannot say is a device: " + JSON.stringify(lines[2]));
  ok(lines[3] && lines[3][1].indexOf("Orb Manager") === 0, label + ": a manager stays Orb Manager: " + JSON.stringify(lines[3]));
  ANSWERS["/api/v1/paired"] = { callers: [] };
}

async function keys(on, label) {
  setNav({ userAgent: UA_WIN });
  var st = JSON.parse(JSON.stringify(STATUS0));
  if (on === undefined) delete st.keys; else st.keys = on;
  ANSWERS["/api/v1/status"] = st;
  fresh(true);
  await boot();
  var shown = on === true;
  ok(BYID.get("keysSec").hidden === !shown, label + ": the API keys section is " + (shown ? "shown" : "hidden") +
     " (hidden=" + BYID.get("keysSec").hidden + ")");
  var t = []; collectText(BYID.get("keysForm"), t);
  ok(shown ? t.indexOf(W["create"]) >= 0 : t.length === 0,
     label + ": the key form is " + (shown ? "drawn" : "not drawn") + " (" + t.length + " texts)");
  ANSWERS["/api/v1/status"] = STATUS0;
}

(async function () {
  await unpaired({ userAgent: UA_WIN }, "computer", "Windows Chrome");
  await unpaired({ userAgent: UA_IPHONE }, "phone", "iPhone Safari");
  await unpaired({ userAgent: UA_ANDROID }, "phone", "Android Chrome");
  await unpaired({ userAgent: UA_MAC, maxTouchPoints: 0 }, "computer", "a Mac");
  await unpaired({ userAgent: UA_MAC, maxTouchPoints: 5 }, "phone", "an iPad that says Macintosh");
  await unpaired({ userAgent: UA_ANDROID, userAgentData: { mobile: false } }, "computer", "userAgentData.mobile false wins");
  await unpaired({ userAgent: UA_WIN, userAgentData: { mobile: true } }, "phone", "userAgentData.mobile true wins");
  await unpaired({ userAgent: "" }, "device", "no user agent");
  await unpaired({}, "device", "no navigator fields");
  await openAsk({ userAgent: UA_WIN }, "computer", "Windows, #open=");
  await openAsk({ userAgent: UA_IPHONE }, "phone", "iPhone, #open=");
  await openAsk({ userAgent: "" }, "device", "unknown, #open=");
  await pairedList({ userAgent: UA_WIN }, "computer", "the list on the Lenovo");
  await pairedList({ userAgent: "" }, "device", "the list on an unknown browser");
  await keys(undefined, "keys: an orb that does not say");
  await keys(false, "keys: the switch off");
  await keys(true, "keys: the switch on");
  console.log("done");
})().catch(function (e) { console.log("FAIL  the driver threw: " + (e && e.stack || e)); });
"""


def main():
    if shutil.which("node") is None:
        print("SKIP node not on PATH: the orb page's device words went undriven")
        return 0
    words = json.loads((ROOT / "main" / "net" / "words.en.json").read_text(encoding="utf-8"))

    def w(k):
        return words["orb.settings." + k]["text"]
    used = w("used-today")
    table = {"create": w("key-create")}
    for dev, sfx in (("phone", ""), ("computer", "-computer"), ("device", "-device")):
        table["pair-this-" + dev] = w("pair-this-" + dev)
        table["help-" + dev] = w("pair-help" + sfx)
        table["name-" + dev] = w({"phone": "pair-name-default", "computer": "pair-name-computer",
                                  "device": "pair-name-device-default"}[dev])
        table["label-" + dev] = w("pair-name-label" + sfx)
        table["you-" + dev] = w("paired-you" + sfx)
        table["open-" + dev] = w("pair-to-open" + sfx).replace("{slug}", "gallery")
    table["computer-today"] = w("paired-line").replace("{kind}", w("kind-computer")).replace("{use}", used)
    table["phone-today"] = w("paired-line").replace("{kind}", w("kind-phone")).replace("{use}", used)
    table["device-never"] = w("paired-line").replace("{kind}", w("kind-device")).replace("{use}", w("never-used"))
    # the English the owner asked for, spelled out once so a words edit cannot drift them
    want = {"pair-this-phone": "Pair this phone", "pair-this-computer": "Pair this computer",
            "pair-this-device": "Pair this device", "you-computer": " · this computer",
            "computer-today": "computer · used today", "open-computer": "Pair this computer to open gallery's page."}
    fails = [k for k, v in want.items() if table[k] != v]
    for k in fails:
        print("FAIL  the words say %r for %s, the owner's words are %r" % (table[k], k, want[k]))
    new = [k for k in words if k.startswith("orb.settings.") and
           any(x in k for x in ("-computer", "-device", "kind-computer", "kind-device"))]
    dash = [k for k in new if "—" in json.dumps(words[k], ensure_ascii=False)]
    for k in dash:
        print("FAIL  %s carries an em dash" % k)
    m = re.search(r"<script>(.*?)</script>", PAGE, re.S)
    ids = [mo.group(1) or "" for mo in re.finditer(r'<section[^>]*\bid="([^"]*)"', PAGE)]
    blanks = len(re.findall(r"<section>", PAGE))
    n, bad = 0, len(fails) + len(dash)
    with tempfile.TemporaryDirectory() as td:
        ppath, dpath = os.path.join(td, "page.js"), os.path.join(td, "driver.js")
        Path(ppath).write_text(m.group(1), encoding="utf-8")
        driver = harness() + DRIVER
        driver = driver.replace("/*SENT*/null", "{}").replace("/*WORDS*/null", json.dumps(table))
        driver = driver.replace("/*SECTIONS*/null", json.dumps([""] * blanks + ids))
        Path(dpath).write_text(driver, encoding="utf-8")
        p = subprocess.run(["node", dpath], capture_output=True, text=True, timeout=300,
                           env=dict(os.environ, ORB_PAGE_JS=ppath))
        out = p.stdout + p.stderr
        for line in out.splitlines():
            if line.startswith("ok ") or line.startswith("FAIL"):
                n += 1
                bad += 0 if line.startswith("ok") else 1
                print(line)
            elif line.strip() and line.strip() != "done":
                print("    " + line)
        if p.returncode != 0 or "done" not in out.splitlines():
            bad += 1
    if bad:
        print("FAIL %d/%d host-settings-device checks" % (bad, n))
        return 1
    print("ok %d/%d host-settings-device checks" % (n, n))
    return 0


if __name__ == "__main__":
    sys.exit(main())
