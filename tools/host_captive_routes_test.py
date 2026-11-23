#!/usr/bin/env python3
"""host_captive_routes_test.py — the setup hotspot's probe doors (bench integration-9b notes).

Two notes from the bench's setup boot:
  - `/favicon.ico` answered the 8,370 B setup page as 200: it rode the captive probes' 302 to `/`,
    and a browser that follows it gets the page back as its icon. It is the orb's icon now
    (h_favicon: image/png, the bytes /icon.png serves).
  - Windows' `/connecttest.txt` got 404 on the hotspot, so a Windows laptop never raised its
    "sign in to network" page. It and `/redirect` (what NCSI opens once it has decided there is a
    portal) now answer h_captive's 302 like the other probes.

The check reads the shipped route table out of main/net/orb_net.c and the class table out of
main/net/orb_auth.c — both textual, the way host_tz_test.py counts routes — and lifts h_favicon:
  1 every probe URI registers h_captive, GET, and is CAPTIVE in orb_auth.c's ROUTES
  2 /favicon.ico registers h_favicon, which answers image/png from the icon blob and never the
    portal 302; it stays CAPTIVE (a phone asks it under whatever Host it guessed)
--mutations plants: favicon-back-on-the-probe, connecttest-unregistered, redirect-unclassed.

Run:  python3 tools/host_captive_routes_test.py [--mutations]
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
PROBES = ["/generate_204", "/hotspot-detect.html", "/gen_204", "/connect/test.php",
          "/connecttest.txt", "/redirect"]


def table(net):
    return {m.group(1): (m.group(2), m.group(3)) for m in re.finditer(
        r'\{ \.uri = "([^"]+)",\s*\.method = (HTTP_[A-Z]+),\s*\.handler = ([a-z_0-9]+) \}', net)}


def classes(auth):
    return {m.group(1): (m.group(2), m.group(3)) for m in re.finditer(
        r'\{ "([^"]+)",\s*ORB_AUTH_M_([A-Z]+),\s*ORB_AUTH_([A-Z_]+) \}', auth)}


def check(net, auth):
    out, ok = [], True
    t, c = table(net), classes(auth)

    def say(cond, what):
        nonlocal ok
        ok = ok and cond
        out.append("%s %s" % ("PASS" if cond else "FAIL", what))

    for p in PROBES:
        say(t.get(p) == ("HTTP_GET", "h_captive"), "%s registers GET h_captive (got %s)" % (p, t.get(p)))
        say(c.get(p) == ("GET", "CAPTIVE"), "%s is CAPTIVE in orb_auth.c (got %s)" % (p, c.get(p)))
    say(t.get("/favicon.ico") == ("HTTP_GET", "h_favicon"),
        "/favicon.ico registers GET h_favicon (got %s)" % (t.get("/favicon.ico"),))
    say(c.get("/favicon.ico") == ("GET", "CAPTIVE"), "/favicon.ico stays CAPTIVE (any Host)")
    m = re.search(r"static esp_err_t h_favicon\(httpd_req_t \*req\)\n\{.*?\n\}", net, re.S)
    body = m.group(0) if m else ""
    say(bool(m), "h_favicon is defined")
    say('httpd_resp_set_type(req, "image/png")' in body and "icon_png_start" in body
        and "gate_send_portal" not in body and "HTML_LANDING" not in body,
        "h_favicon answers the icon's PNG, never the portal 302 or the setup page")
    return ok, out


MUTANTS = {
    "favicon-back-on-the-probe": ("net", '.handler = h_favicon }', '.handler = h_captive }'),
    "connecttest-unregistered": ("net", '        { .uri = "/connecttest.txt",   .method = HTTP_GET, .handler = h_captive },\n', ""),
    "redirect-unclassed": ("auth", '    { "/redirect",                 ORB_AUTH_M_GET,  ORB_AUTH_CAPTIVE },\n', ""),
}


def main():
    net = open(os.path.join(ROOT, "main/net/orb_net.c"), encoding="utf-8").read()
    auth = open(os.path.join(ROOT, "main/net/orb_auth.c"), encoding="utf-8").read()
    ok, out = check(net, auth)
    if "--mutations" in sys.argv:
        if not ok:
            print("\n".join(out))
            sys.exit("the unmutated tree is red")
        rc = 0
        for name, (which, old, new) in MUTANTS.items():
            src = net if which == "net" else auth
            if src.count(old) != 1:
                print("MUT-FAIL stale anchor: %s" % name); rc = 1; continue
            mok, mout = check(src.replace(old, new) if which == "net" else net,
                              auth if which == "net" else src.replace(old, new))
            red = [ln for ln in mout if ln.startswith("FAIL")]
            print("%s %s :: %s" % ("MUT-ESCAPED" if mok else "MUT-CAUGHT", name, "; ".join(red)[:140]))
            rc |= 1 if mok else 0
        return rc
    print("\n".join(out))
    print("host_captive_routes_test: %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
