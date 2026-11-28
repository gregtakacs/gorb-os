#!/usr/bin/env python3
"""v1.9.10 (Bronze, 2026-11-28): a busy card is never "no themes on the card".

    python3 tools/host_themes_busy_test.py

greg deleted a theme on the orb's own page while the orb installed a theme from the site; the
list read lost the card to the install (orb_theme_scan answers -1 while an upload or a store
holds it) and h_sd answered mounted:true with themes:[], which the page drew as "No themes on
the card." A refresh brought them back.

  door    h_sd says listed:false (and a Retry-After) when the walk did not read a mounted card,
          keeping its 200 and every other key (the hub reads uploading/job_busy off the same
          body); listed comes from the scan's own result
  page    the page's whole <script> runs under node, in the stub DOM and mock orb of
          tools/host_page_reset_test.py (its DRIVER_A and DRIVER_B, read out of that file):
          listed:false draws the busy line, never the "no themes" one; it asks again after 1 s,
          2 s, 4 s, then every 8 s; the list draws as soon as a read succeeds and the retries
          stop; an older orb (no listed key) that says uploading or job_busy with no rows is
          busy too; a card that read empty still says "No themes on the card." and asks nothing
  words   the busy line is in words.en.json, no em dash
The page part SKIPs (exit 0) only when node is absent; the door and words parts always run.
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
import host_settings_device_test as dev  # noqa: E402  its harness() reads DRIVER_A/B

DRIVER = r"""
function collectText(node, out) {
  if (!node) return;
  if (node.textContent) out.push(node.textContent);
  (node.childNodes || []).forEach(function (c) { collectText(c, out); });
}
function textOf(id) { var t = []; collectText(BYID.get(id), t); return t.join("|"); }
process.on("unhandledRejection", function () { });
Object.defineProperty(globalThis, "navigator", { value: { userAgent: "" }, configurable: true, writable: true });
var W = /*WORDS*/null;
// sortApps walks box.children, which the shared stub DOM does not carry: the element list
makeEl = (function (orig) {
  return function (tag, id) {
    var e = orig(tag, id);
    Object.defineProperty(e, "children", { get: function () { return this.childNodes; } });
    return e;
  };
})(makeEl);
function sdReads() { return REQ.filter(function (r) { return r.path === "/api/v1/sd"; }).length; }
async function tick(ms) { runTimers(ms); await flush(3000); }
var ROW = { name: "Aviator", id: "clock-aviator", app: "clock", why: "", bytes: 1, serial: 1, design: 0,
            baked: 0, ok: true, active: false, changed: false, fmt: 3, sects: 1, stored: false, chosen: false };

(async function () {
  // ---- the install holds the card: listed:false ----
  ANSWERS["/api/v1/apps"] = { installed: [{ slug: "clock", title: "Clock" }] };
  ANSWERS["/api/v1/sd"] = { mounted: true, listed: false, uploading: false, job_busy: true, card_count: 0, themes: [] };
  fresh(true);
  await boot();
  var t = textOf("pager");
  ok(t.indexOf(W.busy) >= 0, "listed:false draws the busy line (" + JSON.stringify(t) + ")");
  ok(t.indexOf(W.none) < 0, "and never the 'no themes' line");
  var n0 = sdReads();
  await tick(999);
  ok(sdReads() === n0, "no second read before 1 s");
  await tick(2);
  ok(sdReads() === n0 + 1, "a second read at 1 s (" + (sdReads() - n0) + ")");
  await tick(1998);
  ok(sdReads() === n0 + 1, "then none before 2 s more");
  await tick(2);
  ok(sdReads() === n0 + 2, "the third at 2 s more");
  await tick(4000);
  ok(sdReads() === n0 + 3, "the fourth at 4 s more");
  await tick(8000);
  ok(sdReads() === n0 + 4, "then every 8 s");
  await tick(8000);
  ok(sdReads() === n0 + 5, "the wait stays at 8 s");
  ok(textOf("pager").indexOf(W.none) < 0, "still busy, still never 'no themes'");
  // ---- the card is free again: the next read draws the list, and the retries stop ----
  ANSWERS["/api/v1/sd"] = { mounted: true, listed: true, uploading: false, job_busy: false, card_count: 1, themes: [ROW] };
  await tick(8000);
  t = textOf("pager");
  ok(t.indexOf("Aviator") >= 0 && t.indexOf(W.busy) < 0, "the read that succeeds draws the list (" + JSON.stringify(t) + ")");
  var n1 = sdReads();
  await tick(60000);
  ok(sdReads() === n1, "and nothing asks again after it (" + (sdReads() - n1) + " more)");

  // ---- an older orb: no listed key, a busy card with no rows ----
  ANSWERS["/api/v1/sd"] = { mounted: true, uploading: true, job_busy: false, card_count: 0, themes: [] };
  fresh(true);
  await boot();
  t = textOf("pager");
  ok(t.indexOf(W.busy) >= 0 && t.indexOf(W.none) < 0, "an older orb's uploading card with no rows is busy (" + JSON.stringify(t) + ")");

  // ---- a card that really read empty ----
  ANSWERS["/api/v1/apps"] = { installed: [] };
  ANSWERS["/api/v1/sd"] = { mounted: true, listed: true, uploading: false, job_busy: false, card_count: 0, themes: [] };
  fresh(true);
  await boot();
  t = textOf("pager");
  ok(t.indexOf(W.none) >= 0 && t.indexOf(W.busy) < 0, "a card that read empty says so (" + JSON.stringify(t) + ")");
  n0 = sdReads();
  await tick(60000);
  ok(sdReads() === n0, "and asks nothing more");

  // ---- no card ----
  ANSWERS["/api/v1/sd"] = { mounted: false, listed: false, themes: [] };
  fresh(true);
  await boot();
  t = textOf("pager");
  ok(t.indexOf(W.nocard) >= 0 && t.indexOf(W.busy) < 0, "no card is no card, not busy (" + JSON.stringify(t) + ")");
  console.log("done");
})().catch(function (e) { console.log("FAIL  the driver threw: " + (e && e.stack || e)); });
"""


def door_checks(net):
    """The firmware side: listed comes from the scan, and a busy card asks to be asked again."""
    out = []
    i = net.find("static esp_err_t h_sd(httpd_req_t *req)")
    body = net[i:net.find("\n}\n", i)] if i >= 0 else ""
    out.append(("door: h_sd exists", bool(body)))
    out.append(("door: listed is the scan's own result (n >= 0)",
                re.search(r"const int n = orb_theme_scan\(ent, THEME_LIST_MAX\);[\s\S]*?const bool listed = n >= 0;", body) is not None))
    out.append(("door: a mounted card the walk did not read sends Retry-After",
                'if (!listed && orb_sd_mounted()) httpd_resp_set_hdr(req, "Retry-After", "2");' in body))
    out.append(("door: the body carries listed beside mounted, and keeps uploading and job_busy",
                '{\\"mounted\\":%s,\\"listed\\":%s,' in body and '\\"uploading\\":%s' in body
                and '\\"job_busy\\":%s' in body
                and re.search(r'orb_sd_mounted\(\) \? "true" : "false",\s*listed \? "true" : "false",', body) is not None))
    out.append(("door: still a 200 (the hub's reading of uploading/job_busy is unchanged)",
                "503" not in body))
    return out


def main():
    words = json.loads((ROOT / "main" / "net" / "words.en.json").read_text(encoding="utf-8"))
    net = (ROOT / "main" / "net" / "orb_net.c").read_text(encoding="utf-8")
    checks = door_checks(net)
    busy = words.get("orb.settings.themes-busy", {}).get("text", "")
    checks.append(("words: orb.settings.themes-busy says the card is busy and that it tries again",
                   busy == "The card is busy; trying again."))
    checks.append(("words: no em dash in the busy line", "—" not in busy))
    n, bad = 0, 0
    for name, ok in checks:
        n += 1
        bad += 0 if ok else 1
        print(("ok    " if ok else "FAIL  ") + name)
    if shutil.which("node") is None:
        print("SKIP node not on PATH: the page's busy path went undriven")
    else:
        page = orb_page_words.built("settings")
        table = {"busy": busy, "none": words["orb.settings.themes-none"]["text"],
                 "nocard": words["orb.settings.themes-no-card"]["text"]}
        m = re.search(r"<script>(.*?)</script>", page, re.S)
        ids = [mo.group(1) or "" for mo in re.finditer(r'<section[^>]*\bid="([^"]*)"', page)]
        blanks = len(re.findall(r"<section>", page))
        with tempfile.TemporaryDirectory(dir=os.environ.get("THEMES_BUSY_TMP")) as td:
            ppath, dpath = os.path.join(td, "page.js"), os.path.join(td, "driver.js")
            Path(ppath).write_text(m.group(1), encoding="utf-8")
            driver = dev.harness() + DRIVER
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
                print("FAIL  the driver did not finish (rc %d)" % p.returncode)
    if bad:
        print("FAIL %d/%d host-themes-busy checks" % (bad, n))
        return 1
    print("ok %d/%d host-themes-busy checks" % (n, n))
    return 0


if __name__ == "__main__":
    sys.exit(main())
