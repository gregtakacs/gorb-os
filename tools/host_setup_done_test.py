#!/usr/bin/env python3
"""host_setup_done_test.py: a setup boot ends seconds after its lease, not two minutes (v1.9.17).

    python3 tools/host_setup_done_test.py   (rc 0 = pass)

Owner 2026-12-04 (v1.9.16): "when I set up an orb from scratch on the site after I put in the
wifi, it stays on the AP/QR for a long time. Eventually it rebooted but it took forever." Bench
v1.9.16e E0 shows why: the site's cable PROV leased at 13001.05 s and the setup boot's only exit,
ap_close -> setup_reboot, came at 13121.07 s ("SoftAP down (lease held, hold expired)"), exactly
CONFIG_ORB_NET_AP_HOLD_S = 120 s later, with the QR on the glass all along. The hold is for the
phone whose captive page is on the hotspot; a cable join has none.

orb_net.c's pure decision (setup_ap_close_in_s, setup_phase_closing and their two constants) is
lifted VERBATIM and compiled with gcc into a timeline driver that replays the radio task's rule:
decide at the lease (the deadline is lease + hold), decide again whenever a phone joins or leaves
a page join's hotspot, close when the timer fires. The rows are the fresh-orb timelines:

  cable     /setup's PROV, nobody on the hotspot          -> closes and restarts at lease + 4 s
  E0        the same with a phone auto-joined to the open hotspot (the bench's ea224533d8d2), a
            phone that then leaves and comes back        -> still lease + 4 s (cable: no postpone)
  page      the phone's page joined, the phone stays     -> the whole 120 s hold, as before
  left      the phone leaves 30 s in                     -> 10 s later
  late      the phone leaves 115 s in                    -> at 120 s, never past the hold
  channel   the phone drops at +1 s (the AP follows the router's channel) and is back at +5 s
                                                          -> the hold again
  zero      CONFIG_ORB_NET_AP_HOLD_S = 0                 -> at once, whoever asked

Mutants (the old 120 s for a cable join, a lost clamp, a roster that a cable join obeys, ...) must
each fail a row. The lints then pin the glue a host build cannot run: the join's source rides
NET_CMD_JOIN from the two doors; nothing closes or reboots without a lease (the AP stays the only
door); the sojourn and the reboot path are untouched; the glass hides the code and says it joined
in words from orb_claim_words.h.
"""
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NET = os.path.join(ROOT, "main", "net")
fails = []
runs = [0]


def check(ok, why):
    runs[0] += 1
    if not ok:
        fails.append(why)
        print("FAIL  " + why)


def fn(src, sig):
    i = src.index(sig)
    j = src.index("\n}\n", i)
    return src[i:j + 3]


def lift(net):
    parts = []
    for name in ("SETUP_DONE_GRACE_S", "SETUP_AP_EMPTY_S"):
        m = re.search(r"^#define %s\s+\d+\s*$" % name, net, re.M)
        if not m:
            sys.exit("COMPILE: #define %s not found in orb_net.c" % name)
        parts.append(m.group(0))
    m = re.search(r"^enum \{ SETUP_PHASE_NONE[^;]*;", net, re.M)
    if not m:
        sys.exit("COMPILE: the SETUP_PHASE enum is not in orb_net.c")
    parts.append(m.group(0))
    parts.append(fn(net, "static uint32_t setup_ap_close_in_s("))
    parts.append(fn(net, "static bool setup_phase_closing("))
    return "\n".join(parts)


DRIVER = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
@LIFTED@

/* The radio task's rule, replayed in whole seconds: an event list of (t, +1 phone / -1 phone). */
typedef struct { int t; int d; } ev_t;
static void run(const char *row, bool cable, int hold, int lease_t, unsigned n0, const ev_t *ev, int nev)
{
    unsigned n = n0;
    const int deadline = lease_t + hold;
    int close_at = lease_t + (int)setup_ap_close_in_s(cable, n, (uint32_t)hold);
    int phase = setup_phase_closing(cable, n) ? SETUP_PHASE_CLOSING : SETUP_PHASE_PHONE;
    const int phase_at_lease = phase;
    for (int i = 0; i < nev; i++) {
        if (ev[i].t >= close_at) break;               /* the timer fired first: closed */
        if (ev[i].d > 0) n++; else if (n) n--;
        if (cable) continue;                          /* NET_CMD_AP_ROSTER: !s_join_cable only */
        const int left = deadline - ev[i].t;
        close_at = ev[i].t + (int)setup_ap_close_in_s(cable, n, (uint32_t)(left > 0 ? left : 0));
        phase = setup_phase_closing(cable, n) ? SETUP_PHASE_CLOSING : SETUP_PHASE_PHONE;
    }
    printf("%s close=%d phase_at_lease=%d\n", row, close_at - lease_t, phase_at_lease);
}

int main(void)
{
    const ev_t none[1] = {{0, 0}};
    const ev_t e0[2] = {{12, -1}, {13, +1}};
    const ev_t left[1] = {{40, -1}};
    const ev_t late[1] = {{125, -1}};
    const ev_t chan[2] = {{11, -1}, {15, +1}};
    run("cable",   true,  120, 10, 0, none, 0);
    run("E0",      true,  120, 10, 1, e0, 2);
    run("page",    false, 120, 10, 1, none, 0);
    run("left",    false, 120, 10, 1, left, 1);
    run("late",    false, 120, 10, 1, late, 1);
    run("channel", false, 120, 10, 1, chan, 2);
    run("empty",   false, 120, 10, 0, none, 0);
    run("zero",    false, 0,   10, 1, none, 0);
    run("zerocab", true,  0,   10, 0, none, 0);
    printf("grace=%d empty=%d\n", SETUP_DONE_GRACE_S, SETUP_AP_EMPTY_S);
    return 0;
}
"""

# row -> (seconds from the lease to the close, the glass's phase at the lease: 2 restarting, 1 phone)
WANT = {
    "cable":   (4, 2),
    "E0":      (4, 2),
    "page":    (120, 1),
    "left":    (40, 1),
    "late":    (120, 1),
    "channel": (120, 1),
    "empty":   (10, 2),
    "zero":    (0, 1),
    "zerocab": (0, 2),
}


def build_and_run(lifted, tmp, tag):
    c = os.path.join(tmp, tag + ".c")
    exe = os.path.join(tmp, tag)
    with open(c, "w") as f:
        f.write(DRIVER.replace("@LIFTED@", lifted))
    cc = subprocess.run(["gcc", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-o", exe, c],
                        capture_output=True, text=True)
    if cc.returncode:
        return None, cc.stderr
    out = subprocess.run([exe], capture_output=True, text=True, timeout=10).stdout
    return out, None


def table_fails(out):
    got, bad = {}, []
    for line in out.splitlines():
        m = re.match(r"(\w+) close=(-?\d+) phase_at_lease=(\d+)$", line)
        if m:
            got[m.group(1)] = (int(m.group(2)), int(m.group(3)))
    for row, want in WANT.items():
        if got.get(row) != want:
            bad.append("%s: close %s, want %s (seconds after the lease, glass phase)" % (row, got.get(row), want))
    m = re.search(r"grace=(\d+) empty=(\d+)", out)
    if not m or not (2 <= int(m.group(1)) <= 5):
        bad.append("the cable grace is not 2..5 s: /setup's HOME lands at +1.5 s, the restart must follow it")
    if not m or not (int(m.group(1)) < int(m.group(2)) < 120):
        bad.append("the empty-hotspot wait is not between the grace and the hold")
    return bad


MUTANTS = [
    ("a cable join waits out the hold (v1.9.16)", "if (cable_join)         want = SETUP_DONE_GRACE_S;", "if (0)         want = SETUP_DONE_GRACE_S;"),
    ("the hold no longer bounds the answer", "return want < hold_left_s ? want : hold_left_s;", "return want;"),
    ("an empty hotspot is ignored", "else if (stations == 0) want = SETUP_AP_EMPTY_S;", "else if (0) want = SETUP_AP_EMPTY_S;"),
    ("an empty hotspot closes on the spot", "#define SETUP_AP_EMPTY_S   10", "#define SETUP_AP_EMPTY_S   0"),
    ("a two-minute grace", "#define SETUP_DONE_GRACE_S 4", "#define SETUP_DONE_GRACE_S 120"),
    ("the glass says restarting with a phone on the page", "return cable_join || stations == 0;", "return true;"),
    ("the glass never says restarting for a cable join", "return cable_join || stations == 0;", "return stations == 0;"),
]
DRIVER_MUTANTS = [
    ("a cable join obeys the roster (a phone postpones the restart)", "if (cable) continue;", "if (0) continue;"),
]


def lints(net, view, words, hdr):
    # the source of the join rides the message, from the two doors
    pf = net[net.index('if (vlen == 4 && !memcmp(line, "PROV", 4)) {'):]
    pf = pf[:pf.index('if (vlen == 3 && !memcmp(line, "TRY", 3)) {')]
    check(pf.count("net_post_join(ssid, pass, true)") == 2, "serial PROV does not post its joins as cable joins")
    hj = net[net.index("static esp_err_t h_wifi_join("):]
    hj = hj[:hj.index("\n}\n")]
    check("net_post_join(ssid, pass, false)" in hj, "the page's join is not posted as a page join")
    check(".arg = cable ? 1 : 0" in fn(net, "static bool net_post_join("), "net_post_join drops the join's source")
    join = net[net.index("case NET_CMD_JOIN:"):]
    join = join[:join.index("break;")]
    check("s_join_cable = m.arg == 1;" in join, "NET_CMD_JOIN does not record who asked")
    # the lease decides, and nothing decides without one
    hold = net[net.index("case NET_CMD_AP_HOLD:"):]
    hold = hold[:hold.index("case NET_CMD_AP_EXPIRED:")]
    check("s_ap_deadline_us = esp_timer_get_time() + (int64_t)m.arg * 1000000;" in hold and
          'setup_ap_decide("lease");' in hold, "the lease no longer starts the setup hotspot's hold and decision")
    check("if (!s_join_cable) setup_ap_decide(" in hold, "a phone joining or leaving can postpone a cable join's restart")
    dec = fn(net, "static void setup_ap_decide(")
    check("if (!s_setup_boot || !s_ap_up || !s_sta_up || s_ap_deadline_us == 0) return;" in dec,
          "setup_ap_decide can close the hotspot without a lease (the AP is the only door then)")
    check("setup_ap_close_in_s(s_join_cable, stations, left_s)" in dec and
          'arm_oneshot(s_ap_timer, in_s, "setup ap close")' in dec and 'ap_close("lease held, hold expired")' in dec,
          "setup_ap_decide does not arm the close the pure rule computed")
    check("the orb restarts in %u s" in dec, "the bench's serial line for the decision is gone")
    on_ip = fn(net, "static void on_ip(")
    a, b = on_ip.find("net_post(NET_CMD_STORE_CREDS, 0)"), on_ip.find("net_post(NET_CMD_AP_HOLD, CONFIG_ORB_NET_AP_HOLD_S)")
    check(0 <= a < b, "the credential write is no longer posted ahead of the hold that ends a setup boot")
    exp = net[net.index("case NET_CMD_AP_EXPIRED:"):]
    exp = exp[:exp.index("case NET_CMD_SCAN:")]
    check('if (s_sta_up) ap_close("lease held, hold expired");' in exp, "AP_EXPIRED closes without a lease")
    check("sojourn_reboots(s_sta_up, s_prov_recovery_session)" in exp and "orb_net_request_provisioning" not in exp,
          "the recovery sojourn changed (it must never request provisioning: the setup loop)")
    check("s_setup_phase = SETUP_PHASE_NONE;" in exp, "a lost lease does not give the code back to the glass")
    ap = fn(net, "static void ap_close(")
    check("setup_reboot(why);" in ap and "orb_claim_busy()" in ap, "the close no longer reboots (after a claim) a setup boot")
    check("if (s_setup_boot) s_setup_phase = SETUP_PHASE_CLOSING;" in ap, "the glass is not told the hotspot closed")
    # the roster
    for ev, op in (("case WIFI_EVENT_AP_STACONNECTED:", "s_ap_sta_n++;"), ("case WIFI_EVENT_AP_STADISCONNECTED:", "if (s_ap_sta_n) s_ap_sta_n--;")):
        body = net[net.index(ev):]
        body = body[:body.index("break;\n    }") if "{" in body[:len(ev) + 3] else body.index("break;")]
        check(op in body and "net_post(NET_CMD_AP_ROSTER, 0);" in body, "%s does not keep the hotspot's roster" % ev)
    for ev in ("case WIFI_EVENT_AP_START:", "case WIFI_EVENT_AP_STOP:"):
        body = net[net.index(ev):]
        body = body[:body.index("break;")]
        check("s_ap_sta_n = 0;" in body, "%s does not reset the roster" % ev)
    js = fn(net, "int orb_net_setup_joined(")
    check("s_setup_boot && s_sta_up ? s_setup_phase : SETUP_PHASE_NONE" in js, "the glass can say joined with no lease")
    check("int orb_net_setup_joined(char *ssid, size_t cap);" in hdr, "orb_net.h does not declare orb_net_setup_joined")
    # the glass
    jv = fn(view, "static void joined_show(")
    check("lv_obj_add_flag(s_img, LV_OBJ_FLAG_HIDDEN);" in jv, "the joined card leaves the QR on the glass")
    check("ORB_SETUP_W_JOINED" in jv and "ORB_SETUP_W_RESTARTING" in jv and "ORB_SETUP_W_ON_PHONE" in jv,
          "the joined card's words are not the word file's")
    check(not re.search(r'lv_label_set_text\([^,]+,\s*"', jv), "the joined card spells a word in C")
    poll = fn(view, "static void poll_cb(")
    check("orb_net_setup_joined(s_joined_net, sizeof s_joined_net)" in poll and "set_blank(false);" in poll,
          "the setup screen does not poll the join, or leaves the joined card dark")
    i_cf, i_j = poll.find("orb_confirm_pending("), poll.find("orb_net_setup_joined(")
    check(0 <= i_cf < i_j, "the joined card would cover the claim's knob question")
    check("s_joined_shown = 0;" in fn(view, "static void sdw_show("), "giving the code back does not reset the joined card")
    for k, v in (("ORB_SETUP_W_JOINED", "Wi-Fi joined"), ("ORB_SETUP_W_RESTARTING", "Restarting now"),
                 ("ORB_SETUP_W_ON_PHONE", "Finish on your phone")):
        m = re.search(r'#define %s\s+"([^"]*)"' % k, words)
        check(m is not None and m.group(1) == v, "%s is %r, want %r" % (k, m and m.group(1), v))
        check(m is not None and all(ord(ch) < 128 for ch in m.group(1)), "%s is not ASCII (the glass fonts)" % k)
    check("—" not in fn(net, "static void setup_ap_decide(") and "—" not in jv, "an em dash in the new text")


def main():
    net = open(os.path.join(NET, "orb_net.c"), encoding="utf-8").read()
    hdr = open(os.path.join(NET, "orb_net.h"), encoding="utf-8").read()
    words = open(os.path.join(NET, "orb_claim_words.h"), encoding="utf-8").read()
    view = open(os.path.join(ROOT, "main", "setup", "setup_view.c"), encoding="utf-8").read()
    lifted = lift(net)
    with tempfile.TemporaryDirectory() as tmp:
        out, err = build_and_run(lifted, tmp, "base")
        if out is None:
            print("COMPILE error:\n" + err)
            return 1
        print(out.strip())
        for b in table_fails(out):
            check(False, b)
        caught = 0
        for name, old, new in MUTANTS:
            if lifted.count(old) != 1:
                check(False, "mutant anchor %r is not one lifted line" % name)
                continue
            mo, merr = build_and_run(lifted.replace(old, new), tmp, "m%d" % caught)
            if mo is None or table_fails(mo):
                caught += 1
            else:
                print("SURVIVED  " + name)
        global DRIVER
        base_driver = DRIVER
        for name, old, new in DRIVER_MUTANTS:
            if base_driver.count(old) != 1:
                check(False, "driver mutant anchor %r is not one line" % name)
                continue
            DRIVER = base_driver.replace(old, new)
            mo, _ = build_and_run(lifted, tmp, "d%d" % caught)
            DRIVER = base_driver
            if mo is None or table_fails(mo):
                caught += 1
            else:
                print("SURVIVED  " + name)
        total = len(MUTANTS) + len(DRIVER_MUTANTS)
        check(caught == total, "mutants: %d/%d caught" % (caught, total))
        print("mutants: %d/%d caught" % (caught, total))
    lints(net, view, words, hdr)
    print("%d checks, %d failed" % (runs[0], len(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
