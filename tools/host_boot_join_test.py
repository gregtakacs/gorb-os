#!/usr/bin/env python3
"""host_boot_join_test.py — the boot's Wi-Fi join pushes the stored profile without racing the
driver's own connect (bench integration-7, console-01 08:01:57).

Every configured boot logged

    E wifi:sta is connecting, cannot set config
    E orb_net: set_config(GTROUTER2): ESP_ERR_WIFI_STATE
    E orb_net: join(GTROUTER2) on radio task: ESP_ERR_WIFI_STATE

and then joined anyway: WIFI_EVENT_STA_START called esp_wifi_connect() on the driver's cached
copy of the last profile (nvs.net80211), so the boot JOIN that pushes `storage`'s pair found the
station mid-connect and was refused. It "worked" only while the cache matched `storage`. The
boot now sets s_boot_join before esp_wifi_start and the first STA_START spends it instead of
connecting; the JOIN connects with the stored pair.

This lifts the REAL `case WIFI_EVENT_STA_START:` arm out of main/net/orb_net.c and drives it:
  1 boot-with-join     the boot's STA_START does not connect, and spends the flag
  2 later-start        a later STA_START (a radio restart) connects as before
  3 provisioning       a provisioning start never connects
and checks the bring-up's order: the flag is set from !s_provisioning right before
esp_wifi_start(), and the OOM fallback that applies inline clears it.
--mutations plants: no-flag (the pre-fix arm) — it must turn case 1 red.

Run:  python3 tools/host_boot_join_test.py [--mutations]
"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))

HAR = r"""
#include <stdbool.h>
#include <stdio.h>
static volatile bool s_boot_join, s_provisioning;
static int g_connects;
static int esp_wifi_connect(void) { g_connects++; return 0; }
enum { WIFI_EVENT_STA_START = 2, OTHER = 99 };
static void on_event(int id)
{
    switch (id) {
%s
    default: break;
    }
}
static int fails;
static void expect(const char *n, bool ok) { printf("%%s %%s\n", ok ? "PASS" : "FAIL", n); if (!ok) fails++; }
int main(void)
{
    s_provisioning = false; s_boot_join = true; g_connects = 0;
    on_event(WIFI_EVENT_STA_START);
    expect("case1 the boot's start does not connect", g_connects == 0);
    expect("case1 the flag is spent", !s_boot_join);
    on_event(WIFI_EVENT_STA_START);
    expect("case2 a later start connects", g_connects == 1);
    s_provisioning = true; s_boot_join = false; g_connects = 0;
    on_event(WIFI_EVENT_STA_START);
    expect("case3 provisioning never connects", g_connects == 0);
    return fails ? 1 : 0;
}
"""


def lift_arm(net_c):
    m = re.search(r"    case WIFI_EVENT_STA_START:\n[\s\S]*?\n        break;\n", net_c)
    if not m:
        sys.exit("could not lift the WIFI_EVENT_STA_START arm from orb_net.c — did it move?")
    return m.group(0)


def order_ok(net_c):
    i = net_c.find("    s_boot_join = !s_provisioning && s_net_q != NULL;")
    j = net_c.find("const esp_err_t ws_err = esp_wifi_start();")
    k = net_c.find("if (!s_provisioning && !net_post_join(ssid, pass, false)) {")
    fb = net_c[k:net_c.find("\n    }", k)] if k >= 0 else ""
    return 0 <= i < j < k and "s_boot_join = false;" in fb


def run(net_c):
    with tempfile.TemporaryDirectory() as w:
        c, exe = os.path.join(w, "bj.c"), os.path.join(w, "bj")
        open(c, "w").write(HAR % lift_arm(net_c))
        r = subprocess.run(["gcc", "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-o", exe, c],
                           capture_output=True, text=True)
        if r.returncode:
            return False, "build failed:\n" + r.stderr[-2000:]
        r = subprocess.run([exe], capture_output=True, text=True, timeout=30)
        out = r.stdout
    o = order_ok(net_c)
    out += "%s order: flag before esp_wifi_start, cleared by the inline fallback\n" % ("PASS" if o else "FAIL")
    return r.returncode == 0 and o, out


def main():
    root = os.path.normpath(os.path.join(HERE, ".."))
    if "--root" in sys.argv:
        root = sys.argv[sys.argv.index("--root") + 1]
    net_c = open(os.path.join(root, "main/net/orb_net.c"), encoding="utf-8").read()
    ok, out = run(net_c)
    if "--mutations" in sys.argv:
        if not ok:
            print(out, end="")
            sys.exit("the unmutated tree is red")
        old = "        if (s_boot_join) { s_boot_join = false; break; }\n"
        if net_c.count(old) != 1:
            print("MUT-FAIL stale anchor: no-flag")
            return 1
        mok, mout = run(net_c.replace(old, ""))
        red = [ln for ln in mout.splitlines() if ln.startswith("FAIL")]
        print("%s no-flag :: %s" % ("MUT-ESCAPED" if mok else "MUT-CAUGHT", "; ".join(red)))
        return 1 if mok else 0
    print(out, end="")
    print("host_boot_join_test: %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
