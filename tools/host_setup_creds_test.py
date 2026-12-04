#!/usr/bin/env python3
"""v1.9.8 (owner 2026-11-28): a network given in a setup boot is still stored after the reboot.

    python3 tools/host_setup_creds_test.py

greg's wiped orb fell back to its hotspot after a USB setup (PROV, the lease reboot, a later
SETUP-RESTART dial). The site's half is fixed; this pins the firmware's, read off orb_net.c:

  pending   PROV never writes NVS: the pair waits (net_post_join -> NET_CMD_JOIN -> pend_set)
  lease     on_ip() posts NET_CMD_STORE_CREDS for a lease that answers the join, ahead of the AP
            hold whose close reboots a setup boot, and STORE_CREDS is creds_commit
  reboot    every setup-boot reboot (the AP close after the lease, the claim's end, SETUP-RESTART
            dial) goes through setup_reboot(), which stores a still-pending pair the station
            holds a lease on before esp_restart: a dropped STORE_CREDS (on_ip's post does not
            wait, and an 8-slot queue can be full) no longer loses the network in a boot that
            has no next lease
  forget    nothing in a setup or a plain claim erases the stored network: the only eraser is
            the handover's forgetWifi (orb_studio's forget_now) and the factory reset
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NET = os.path.join(ROOT, "main", "net")


def fn(src, sig):
    i = src.index(sig)
    j = src.index("\n}\n", i)
    return src[i:j]


def main():
    fails, n = [], [0]

    def check(ok, why):
        n[0] += 1
        if not ok:
            fails.append(why)
            print("FAIL  " + why)

    net = open(os.path.join(NET, "orb_net.c"), encoding="utf-8").read()
    prov = net[net.index('if (vlen == 4 && !memcmp(line, "PROV", 4)) {'):]
    prov = prov[:prov.index('if (vlen == 4 && !memcmp(line, "PAIR", 4)) {')]
    check("net_post_join(ssid, pass, true)" in prov and "nvs_set_str" not in prov,
          "PROV writes NVS itself instead of leaving the pair pending")
    check(prov.count("creds_commit(") == 1 and "no radio queue" in prov,
          "PROV commits outside its no-queue fallback")
    join = net[net.index("case NET_CMD_JOIN:"):]
    join = join[:join.index("break;")]
    check("s_joining = true;" in join and "pend_set(m.ssid, m.pass);" in join, "NET_CMD_JOIN no longer holds the pair pending")
    on_ip = fn(net, "static void on_ip(")
    check("lease_verifies_creds(s_pend_valid, answers_a_join)" in on_ip, "on_ip no longer decides the write by the join")
    a, b = on_ip.find("net_post(NET_CMD_STORE_CREDS, 0)"), on_ip.find("net_post(NET_CMD_AP_HOLD")
    check(0 <= a < b, "the credential write is not posted ahead of the AP hold that reboots a setup boot")
    st = net[net.index("case NET_CMD_STORE_CREDS:"):]
    st = st[:st.index("break;")]
    check("if (pend_any()) creds_commit(s_pend_ssid, s_pend_pass);" in st, "STORE_CREDS no longer commits the pair")
    cc = fn(net, "static void creds_commit(")
    check('nvs_set_str(s_nvs, "ssid", ssid)' in cc and "nvs_commit(s_nvs)" in cc, "creds_commit does not persist and commit")
    sr = fn(net, "static void setup_reboot(")
    i_commit, i_restart = sr.find("creds_commit(s_pend_ssid, s_pend_pass);"), sr.find("esp_restart();")
    check(0 <= i_commit < i_restart, "setup_reboot does not store a pending leased pair before it restarts")
    check("pend_any() && s_sta_up" in sr and "esp_wifi_get_config(WIFI_IF_STA, &cur)" in sr and
          "strncmp((const char *)cur.sta.ssid, s_pend_ssid" in sr,
          "setup_reboot stores a pair the station holds no lease on")
    # every reboot of a setup boot goes through setup_reboot
    for why in ("the claim ended", "the claim was refused: owned"):
        check('setup_reboot("%s")' % why in net, "the %r reboot does not go through setup_reboot" % why)
    ap = fn(net, "static void ap_close(")
    check("setup_reboot(why);" in ap, "the AP close after the lease does not go through setup_reboot")
    # who erases the network
    erasers = [m.start() for m in re.finditer(r'nvs_erase_key\(s_nvs, "ssid"\)', net)]
    check(len(erasers) == 1 and "void orb_net_forget_network_on_radio(void)" in net[max(0, erasers[0] - 200):erasers[0]],
          "something besides orb_net_forget_network_on_radio erases the stored ssid")
    callers = []
    for dp, _, fs in os.walk(os.path.join(ROOT, "main")):
        for f in fs:
            if f.endswith(".c"):
                src = open(os.path.join(dp, f), encoding="utf-8").read()
                for m in re.finditer(r"orb_net_forget_network_on_radio\(\);", src):
                    callers.append(f)
    check(callers == ["orb_studio.c"], "the network is forgotten from %r, not only the handover's forgetWifi" % callers)
    studio = open(os.path.join(NET, "orb_studio.c"), encoding="utf-8").read()
    check("if (forget) s_forget_after = true;" in fn(studio, "static bool handover("),
          "forgetWifi is taken from somewhere other than the handover's answer")
    if fails:
        print("FAIL %d/%d setup-creds checks" % (len(fails), n[0]))
        return 1
    print("ok %d/%d setup-creds checks" % (n[0], n[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
