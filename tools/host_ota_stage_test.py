#!/usr/bin/env python3
"""om-fw-2-stager (OM-F2): the firmware stager's contract, checked on the host.

Three things are pinned here that no ESP-IDF build can see:

1. THE DECISION TABLE — orb_ota_policy_decide() is compiled verbatim on host
   gcc (it and orb_version.c are pure C) and driven over every (policy,
   order) pair. LAN keeps the K1-2 ladder: newer is allowed, the identical
   stamp is refused outright, anything else goes to the knob. SITE is the
   one door with no knob: only a provably newer image is allowed; every
   other order is a refusal, and the refusal has a sentence.

2. THE FIVE SENTENCES — the stager's table, main/net/words.en.json, and the
   lint below must agree word for word. orb-manager reads the JSON; the orb
   says the table; if they ever drift, a refusal on the glass is not the
   refusal in the hub. That is what this pins.

3. THE SHAPES — the ladder moved out of orb_net.c whole (the caller must not
   keep a confirm, a signature check or a boot commit of its own), the site
   offer's pair is checked before any stage exists, and the two files are
   registered in main/CMakeLists.txt.

Run with --mutations to check the checks: each mutant breaks one promise in a
copy of the sources, and every mutant must be caught.
"""
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STAGER = os.path.join(ROOT, "main", "net", "orb_ota_stage.c")
POLICY = os.path.join(ROOT, "main", "net", "orb_ota_policy.c")
POLICY_H = os.path.join(ROOT, "main", "net", "orb_ota_policy.h")
VERSION = os.path.join(ROOT, "main", "sign", "orb_version.c")
NET = os.path.join(ROOT, "main", "net", "orb_net.c")
WORDS = os.path.join(ROOT, "main", "net", "words.en.json")
CMAKE = os.path.join(ROOT, "main", "CMakeLists.txt")

MUTATE = "--mutations" in sys.argv

FAILS = []


def say(cond, msg):
    print(("ok    " if cond else "FAIL  ") + msg)
    if not cond:
        FAILS.append(msg)
    return cond


def read(path):
    return open(path, encoding="utf-8").read()


# ---- 1. the compiled decision table ----------------------------------------------

TABLE_MAIN = r"""
#include <stdio.h>
#include "orb_ota_policy.h"
int main(void) {
    static const orb_ota_policy_t ps[2] = {ORB_OTA_LAN, ORB_OTA_SITE};
    static const orb_ver_order_t os[3] = {ORB_VER_NEWER, ORB_VER_IDENTICAL, ORB_VER_ASK};
    for (int p = 0; p < 2; p++)
        for (int o = 0; o < 3; o++)
            printf("%d %d %d\n", ps[p], os[o], (int)orb_ota_policy_decide(ps[p], os[o]));
    return 0;
}
"""

# the table the spec fixes: F-D2.1 (LAN = the K1-2 ladder) and F-D2.2 (SITE =
# only a provably newer image; everything else is the one sentence).
EXPECT = {
    (0, 1): "0",   # LAN,  NEWER      -> ALLOW
    (0, 2): "2",   # LAN,  IDENTICAL  -> REFUSE_SAME
    (0, 3): "1",   # LAN,  ASK        -> ASK_KNOB
    (1, 1): "0",   # SITE, NEWER      -> ALLOW
    (1, 2): "2",   # SITE, IDENTICAL  -> REFUSE_SAME
    (1, 3): "3",   # SITE, ASK        -> REFUSE_NOT_NEWER
}
NAMES = {"0": "ALLOW", "1": "ASK_KNOB", "2": "REFUSE_SAME", "3": "REFUSE_NOT_NEWER"}
ORD_NAME = {1: "NEWER", 2: "IDENTICAL", 3: "ASK"}


def build_table(sources):
    """Compile policy.c (+ orb_version.c) verbatim with a table driver; return rows."""
    with tempfile.TemporaryDirectory() as d:
        c, exe = os.path.join(d, "t.c"), os.path.join(d, "t")
        open(c, "w").write(TABLE_MAIN)
        cmd = ["gcc", "-std=c11", "-Wall", "-Wextra", "-Werror",
               "-I", os.path.join(ROOT, "main", "net"),
               "-I", os.path.join(ROOT, "main", "sign"),
               "-o", exe, c] + sources
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode:
            say(False, "policy does not compile on host:\n" + r.stderr)
            return None
        out = subprocess.run([exe], capture_output=True, text=True)
        rows = {}
        for line in out.stdout.strip().splitlines():
            p, o, dec = line.split()
            rows[(int(p), int(o))] = dec
        return rows


def table_checks():
    rows = build_table([POLICY, VERSION])
    if rows is None:
        return
    for (p, o), want in sorted(EXPECT.items()):
        got = rows.get((p, o), "?")
        say(got == want,
            "decide(%s, %s) -> %s%s" % (["LAN", "SITE"][p], ORD_NAME[o],
                                        NAMES.get(got, "?"),
                                        "" if got == want else "  (want " + NAMES[want] + ")"))


# ---- 2. the five sentences --------------------------------------------------------

SENTENCES = {
    "orb.link.ota-not-newer": "not newer than the running firmware",
    "orb.link.ota-not-offered": "the image is not the version offered",
    "orb.link.ota-damaged": "the download is damaged",
    "orb.link.ota-unsigned": "not signed by a release key this orb trusts",
    "orb.link.ota-too-large": "too large for this orb's update slot",
}


def stager_sentence_table(src):
    """{json key: sentence} straight out of the stager's two tables, joined by enum name."""
    knames = dict((m.group(2), m.group(1)) for m in re.finditer(
        r"\[ORB_OTA_W_([A-Z_]+)\]\s*=\s*\"(orb\.link\.ota-[a-z-]+)\"", src))
    wnames = dict((m.group(1), m.group(2)) for m in re.finditer(
        r"\[ORB_OTA_W_([A-Z_]+)\]\s*=\s*\"(not [^\"]*|the [^\"]*|too [^\"]*)\"", src))
    return dict((key, wnames.get(name)) for key, name in knames.items())


def sentence_checks():
    src = read(STAGER)
    table = stager_sentence_table(src)
    say(len(table) == 5 and all(v for v in table.values()),
        "the stager declares all five why keys and all five sentences (%d paired)" % len(table))
    words = json.loads(read(WORDS))
    for key, text in sorted(SENTENCES.items()):
        say(table.get(key) == text, "the stager says %r for %s" % (text, key))
        say(key in words and words[key].get("text") == text,
            "words.en.json says %r for %s" % (text, key))
    say(sorted(table) == sorted(SENTENCES),
        "the stager's five keys are exactly the pinned five, nothing extra")
    say(re.search(r'\{\\"error\\":\\"refused\\",\\"code\\":\\"%s\\",\\"message\\":\\"%s\\"', src) is not None,
        "a site refusal body carries error, code and message in one shape")


# ---- 3. the shapes ----------------------------------------------------------------

def stager_shape_checks():
    src = read(STAGER)
    gate = src.find("static void ota_stage_gate(")
    begin = src.find("esp_err_t orb_ota_stage_begin(")
    finish = src.find("esp_err_t orb_ota_stage_finish(")
    say(0 < begin < gate < finish, "begin gates before finish, in file order")

    # F-D2.2: the pair is checked while `*out` is still NULL — no stage exists
    # for an offer that cannot name itself.
    pair = src.find("site_pair_ok(", begin)
    first_rej = min(x for x in (src.find("st_reject", begin), src.find("st_send", begin)) if x > 0)
    say(begin < pair < first_rej,
        "begin checks the site pair BEFORE it can answer, erase or claim the door")
    pf = src[src.find("static bool site_pair_ok"):]
    pf = pf[:pf.find("\n}\n") + 3]
    say(re.search(r"strlen\(want_sha\)\s*!=\s*64", pf) is not None,
        "site_pair_ok demands the sha half at exactly 64 chars")
    say(re.search(r"c\s*>=\s*'0'.*c\s*<=\s*'9'", pf) is not None and "'a'" in pf and "'f'" in pf,
        "site_pair_ok checks the sha is lowercase hex, not merely 64 bytes wide")
    say(re.search(r"!want_version\s*\|\|\s*!want_version\[0\]", pf) is not None,
        "site_pair_ok demands the version half is present and not empty")

    # the knob lives behind the policy, not behind a caller
    ask = src.find("orb_confirm_ask(")
    say(0 < gate < ask, "the only orb_confirm_ask call sits inside the gate")
    say(src.find("orb_ota_policy_decide") < ask,
        "the gate asks only where orb_ota_policy_decide says ASK_KNOB")
    # the decide() call is real, and the switch that routes its answer is glued
    # to it: a rename or a detached ask must not pass.
    dec = re.search(r"switch\s*\(\s*orb_ota_policy_decide\s*\(", src)
    say(bool(dec) and dec.start() < src.find("orb_confirm_ask("),
        "the gate switches on the live orb_ota_policy_decide() call BEFORE the knob")

    # one stage: the struct is a single static, the flag moved in with the ladder
    say(re.search(r"EXT_RAM_BSS_ATTR static struct orb_ota_stage s_one", src) is not None,
        "the one stage struct is a single PSRAM static")
    say(re.search(r"static bool s_ota_busy", src) is not None,
        "the busy flag lives in the stager")

    # the ladder never speaks httpd: the caller owns the request (comments may
    # say the word; code may not).
    code = re.sub(r"/\*.*?\*/", " ", re.sub(r"//[^\n]*", "", src), flags=re.S)
    say("httpd_req" not in code and "httpd_resp" not in code and "httpd_" not in code,
        "no httpd call or type crosses the stager")

    # every site refusal marks refused, releases the door, and logs the sentence
    rf = src[src.find("static const char *st_refuse_site"):]
    rf = rf[:rf.find("\n}\n") + 3]
    for needle, why in (("orb_restart_ota_mark(\"refused\")", "marks refused (F8)"),
                        ("s_ota_busy = false", "releases the door"),
                        ("esp_partition_erase_range", "erases a half-written first sector"),
                        ("ESP_LOGW", "logs the refusal")):
        say(needle in rf, "st_refuse_site %s" % why)

    # no reboot anywhere in the stager
    say("esp_restart" not in src, "the stager never reboots the orb")

    # F8 marks, the moved ladder's words
    marks = set(m.group(1) for m in re.finditer(r"orb_restart_ota_(?:mark|stage)\(\"([a-z]+)\"", src))
    for w in ("receiving", "asking", "erasing", "writing", "verifying", "staged", "refused"):
        say(w in marks, "the F8 stage word %r moved with the ladder" % w)


def caller_checks():
    src = read(NET)
    lo = src.find("static esp_err_t h_ota_body(")
    hi = src.find("static esp_err_t h_ota(")
    say(0 < lo < hi, "h_ota_body and its h_ota bracket are both still in orb_net.c")
    body = src[lo:hi]
    for needle in ("X-Orb-Want-Version", "X-Orb-Want-Sha256", "X-Orb-OTA-Policy"):
        say(body.count(needle) == 2,
            "the caller probes and reads %s once each, in that order" % needle)
        i_probe, i_get = body.find(needle), body.rfind(needle)
        say(0 <= i_probe < i_get
            and "hdr_value_len" in body[i_probe - 30:i_probe]
            and "hdr_value_str" in body[i_get - 40:i_get],
            "%s: the length probe precedes the str read" % needle)
    say('strcmp(pol, "site")' in body,
        "only the literal word site selects the site door")
    say("orb_ota_stage_begin(" in body and "orb_ota_stage_feed(" in body
        and "orb_ota_stage_finish(" in body and "orb_ota_stage_abort(" in body,
        "the caller drives the stager through begin/feed/finish/abort")
    for needle in ("orb_confirm_ask", "orb_sig_fw_check", "esp_ota_begin",
                   "esp_ota_set_boot_partition", "ota_too_large_body"):
        say(needle not in body, "the caller keeps no %s of its own" % needle)
    say(body.count("httpd_req_recv(") == 1,
        "the caller reads the body through exactly one httpd_req_recv (the gate's macro)")
    say('httpd_resp_set_hdr(req, "Cache-Control", "no-store")' in body,
        "the caller still answers no-store (the io_heavy bracket is h_ota's own)")
    say(body.count("orb_ota_stage_abort(") >= 2,
        "the caller releases the stage on both the dead-client path and the end")
    say('#include "orb_ota_stage.h"' in src, "orb_net.c includes the stager")


def cmake_checks():
    s = read(CMAKE)
    for rel in ("net/orb_ota_stage.c", "net/orb_ota_policy.c"):
        row = [l for l in s.splitlines() if re.search(r'^\s*"%s"$' % rel, l)]
        say(bool(row), "%s is a live source row in main/CMakeLists.txt" % rel)


# ---- mutations ---------------------------------------------------------------------

def _all_checks(quiet=True):
    """Run the whole battery; return whether ANY check failed. During mutations the
    transient failures are the point — they are reported as the catch, not as suite
    failures, so the list stays exactly what the un-mutated run would have shown."""
    before = len(FAILS)
    table_checks()
    sentence_checks()
    stager_shape_checks()
    caller_checks()
    cmake_checks()
    caught = len(FAILS) > before
    if quiet and caught:
        del FAILS[before:]
    return caught


def mutate_all():
    """Each mutant breaks one promise; every one must be caught."""
    stager, net, words, policy, cmake = (read(p) for p in (STAGER, NET, WORDS, POLICY, CMAKE))

    def restore():
        for p, t in ((STAGER, stager), (NET, net), (WORDS, words), (POLICY, policy), (CMAKE, cmake)):
            open(p, "w").write(t)

    def sub1(path, text, a, b):
        open(path, "w").write(text.replace(a, b, 1))

    mutants = [
        ("policy: the site door sends an unprovable order to the knob",
         lambda: sub1(POLICY, policy, "return ORB_OTA_REFUSE_NOT_NEWER;", "return ORB_OTA_ASK_KNOB;")),
        ("policy: the LAN door refuses what the knob decides",
         lambda: sub1(POLICY, policy, "return ORB_OTA_ASK_KNOB;", "return ORB_OTA_REFUSE_SAME;")),
        ("stager: the damaged sentence reworded",
         lambda: sub1(STAGER, stager, '"the download is damaged"', '"the download looks damaged"')),
        ("words.en.json: the unsigned sentence reworded",
         lambda: sub1(WORDS, words, '"not signed by a release key this orb trusts"',
                      '"not signed by a trusted release key"')),
        ("stager: site_pair_ok waves any 64 bytes through as the sha",
         lambda: sub1(STAGER, stager,
                      "        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f')))",
                      "        if (0)")),
        ("stager: the knob call moves ahead of the policy",
         lambda: sub1(STAGER, stager, "orb_ota_policy_decide", "orb_ota_policy_decide_unused")),
        ("orb_net.c: the caller grows a confirm of its own",
         lambda: sub1(NET, net, "    orb_ota_stage_finish(s);",
                      "    orb_confirm_ask(\"x\", \"y\", 0);\n    orb_ota_stage_finish(s);")),
        ("orb_net.c: the want-version header stops being read",
         lambda: sub1(NET, net, 'httpd_req_get_hdr_value_len(req, "X-Orb-Want-Version")',
                      'httpd_req_get_hdr_value_len(req, "X-Orb-Wont-Version")')),
        ("CMakeLists: the stager is left out of the build",
         lambda: sub1(CMAKE, cmake, '        "net/orb_ota_stage.c"', '#       "net/orb_ota_stage.c"')),
    ]
    for name, break_it in mutants:
        break_it()
        try:
            caught = _all_checks()
        finally:
            restore()
        say(caught, "mutant caught: %s" % name)


def main():
    table_checks()
    sentence_checks()
    stager_shape_checks()
    caller_checks()
    cmake_checks()
    if MUTATE:
        print()
        mutate_all()
    print()
    if FAILS:
        print("host_ota_stage_test: %d FAILED" % len(FAILS))
        return 1
    print("host_ota_stage_test: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
