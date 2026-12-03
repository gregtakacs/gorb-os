#!/usr/bin/env python3
"""host_info_test.py — the INFO verb's line (docs/specs/bf-v191-bench-fixes-firmware.md §4), on host gcc.

main/net/orb_info_core.c makes the one line INFO answers:

    ORB-INFO v=1 wifi=<0|1> link=<0|1> themes=<n> apps=<n> sd=<0|1> hw=<mac>

It is compiled VERBATIM beside a small harness under ASan/UBSan and driven for A4.1 (the fixed key
order, at most 120 bytes, hw lowercase with colons, a buffer too small refused whole). The lints
then pin A4.2 and the glue: the formatter names neither the token, nor the SSID, nor the origin,
nor the orb's name; the verb in orb_net.c answers from the formatter with RAM facts only (no NVS
read on the radio task's turn), reports the card as unknown in a setup boot, and the link fact
comes from the claim module's yes/no, never its origin. BF35 (v1.9.2 §4) adds the rows that
prove the two counts come from the studio gatherer's snapshot, so INFO and a report built from
one gather agree. --mutations proves the checks bite.

Run:  python3 tools/host_info_test.py              (rc 0 = pass)
      python3 tools/host_info_test.py --mutations  (also prove the checks bite)
"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
NET = os.path.join(ROOT, "main", "net")
CORE = os.path.join(NET, "orb_info_core.c")

HARNESS = r"""
#include <stdio.h>
#include <string.h>
#include "orb_info_core.h"

/* BF35 (v1.9.2 §4): the gatherer's publish seam, declared here because the header stays
 * v1.9.1's until the v1.9.2 cut syncs it — the same seam orb_studio.c forward-declares. */
void orb_info_holds_counted(int themes, uint32_t apps);

/* I <cap> <wifi> <link> <themes> <apps> <sd> <mac hex | -> : one answer line.
 * H <themes|-1> <apps>: what the studio's gatherer last counted (H runs before I). */
int main(void)
{
    char ln[256];
    while (fgets(ln, sizeof ln, stdin)) {
        if (ln[0] == 'H') {
            int th; unsigned ap;
            if (sscanf(ln + 2, "%d %u", &th, &ap) != 2) { puts("BAD"); fflush(stdout); continue; }
            orb_info_holds_counted(th, ap);
            puts("COUNTED"); fflush(stdout); continue;
        }
        unsigned cap, w, l, sd; unsigned long th, ap; char mh[32];
        if (sscanf(ln, "I %u %u %u %lu %lu %u %31s", &cap, &w, &l, &th, &ap, &sd, mh) != 7 || cap > 200) {
            puts("BAD"); fflush(stdout); continue;
        }
        unsigned char mac[6];
        const unsigned char *mp = NULL;
        if (strcmp(mh, "-")) {
            for (int i = 0; i < 6; i++) { unsigned v; sscanf(mh + 2 * i, "%2x", &v); mac[i] = (unsigned char)v; }
            mp = mac;
        }
        char out[200];
        memset(out, 'x', sizeof out);
        const int n = orb_info_line(out, cap, w != 0, l != 0, (uint32_t)th, (uint32_t)ap, sd != 0, mp);
        printf("%d|%s\n", n, cap ? out : "");
        fflush(stdout);
    }
    return 0;
}
"""

MAC = "3485180aBBc1".lower()


def build(core_src=None):
    d = tempfile.mkdtemp(prefix="info-")
    core = os.path.join(d, "orb_info_core.c")
    with open(core, "w") as f:
        f.write(core_src if core_src is not None else open(CORE).read())
    h = os.path.join(d, "harness.c")
    with open(h, "w") as f:
        f.write(HARNESS)
    exe = os.path.join(d, "info")
    strict = core_src is None
    cmd = ["gcc", "-std=c11", "-O1", "-g", "-Wall", "-Wextra"] + (["-Werror"] if strict else []) + [
        "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-I", NET, "-o", exe, h, core]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("COMPILE failed:\n" + r.stderr[-2000:])
    return exe


def run(exe, lines):
    r = subprocess.run([exe], input="".join(l + "\n" for l in lines), capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        raise RuntimeError("harness exited %d: %s" % (r.returncode, r.stderr[-800:]))
    return r.stdout.splitlines()


LINE_RE = re.compile(r"^ORB-INFO v=1 wifi=[01] link=[01] themes=\d+ apps=\d+ sd=[01] hw=([0-9a-f]{2}:){5}[0-9a-f]{2} loc=1$")


def core_checks(exe):
    fails = []

    def ck(name, ok):
        if not ok:
            fails.append(name)

    cases = [
        ("I 121 1 1 3 7 1 %s" % MAC, "ORB-INFO v=1 wifi=1 link=1 themes=3 apps=7 sd=1 hw=34:85:18:0a:bb:c1 loc=1"),
        ("I 121 0 0 0 0 0 %s" % MAC, "ORB-INFO v=1 wifi=0 link=0 themes=0 apps=0 sd=0 hw=34:85:18:0a:bb:c1 loc=1"),
        ("I 121 1 0 0 2 0 ffffffffffff", "ORB-INFO v=1 wifi=1 link=0 themes=0 apps=2 sd=0 hw=ff:ff:ff:ff:ff:ff loc=1"),
        ("I 121 5 9 1 1 7 000000000001", "ORB-INFO v=1 wifi=1 link=1 themes=1 apps=1 sd=1 hw=00:00:00:00:00:01 loc=1"),
    ]
    out = run(exe, [c for c, _ in cases])
    for (c, want), got in zip(cases, out):
        ck("A4.1 %s -> %s" % (c, want), got == "%d|%s" % (len(want), want))
        ck("A4.1 the line has the contract's shape: %s" % c, LINE_RE.match(got.split("|", 1)[1]) is not None)
    big = run(exe, ["I 121 1 1 4294967295 4294967295 1 %s" % MAC])[0]
    n, line = big.split("|", 1)
    ck("A4.1 the longest line (every count at its max) fits 120 bytes", 0 < int(n) <= 120 and len(line) == int(n))
    ck("A4.1 the key order is fixed", [k.split("=")[0] for k in line.split()[1:]] == ["v", "wifi", "link", "themes", "apps", "sd", "hw", "loc"])  # v1.9.8: loc last
    ck("A4.1 hw is lowercase with colons", re.search(r"hw=34:85:18:0a:bb:c1 loc=1$", line) is not None)
    small = run(exe, ["I 40 1 1 3 7 1 %s" % MAC, "I 74 1 1 3 7 1 %s" % MAC, "I 75 1 1 3 7 1 %s" % MAC, "I 1 1 1 3 7 1 %s" % MAC])
    ck("A4.1 a buffer too small is refused whole (no cut line)", small[0] == "-1|" and small[3] == "-1|")
    ck("A4.1 one byte short of the line is refused", small[1] == "-1|")
    ck("A4.1 exactly the line and its NUL fits", small[2] == "74|ORB-INFO v=1 wifi=1 link=1 themes=3 apps=7 sd=1 hw=34:85:18:0a:bb:c1 loc=1")
    ck("A4.1 no MAC, no line", run(exe, ["I 121 1 1 3 7 1 -"])[0] == "-1|")

    # BF35 (v1.9.2 §4): the two counts are the gatherer's — the report's reader, now INFO's too.
    want = "ORB-INFO v=1 wifi=1 link=1 themes=9 apps=4 sd=1 hw=34:85:18:0a:bb:c1 loc=1"
    got = run(exe, ["H 9 4", "I 121 1 1 3 7 1 %s" % MAC])
    ck("BF35 the gatherer's counts win the line over the caller's (same set, same counts as the report)",
       got[1] == "%d|%s" % (len(want), want) and LINE_RE.match(got[1].split("|", 1)[1]) is not None)
    got = run(exe, ["H -1 5", "I 121 1 1 3 7 1 %s" % MAC])
    ck("BF35 a card that would not list moves only the apps: the themes count printed stays the caller's",
       got[1] == "74|ORB-INFO v=1 wifi=1 link=1 themes=3 apps=5 sd=1 hw=34:85:18:0a:bb:c1 loc=1")
    got = run(exe, ["H 9 4", "H -1 5", "I 121 1 1 3 7 1 %s" % MAC])
    ck("BF35 and a later unlistable gather keeps the last counted themes rather than print zero",
       got[2] == "74|ORB-INFO v=1 wifi=1 link=1 themes=9 apps=5 sd=1 hw=34:85:18:0a:bb:c1 loc=1")
    got = run(exe, ["I 121 1 1 3 7 1 %s" % MAC])
    ck("BF35 before the first gather of a boot the line prints what the caller passed, as ever",
       got[0] == "74|ORB-INFO v=1 wifi=1 link=1 themes=3 apps=7 sd=1 hw=34:85:18:0a:bb:c1 loc=1")
    return fails


def code_only(src):
    src = re.sub(r"/\*[\s\S]*?\*/", "", src)
    return re.sub(r"//[^\n]*", "", src)


def lint_checks(files):
    fails = []

    def ck(name, ok):
        if not ok:
            fails.append(name)

    core = code_only(files["main/net/orb_info_core.c"]).lower()
    ck("A4.2 the formatter names neither the token, nor the SSID, nor the origin, nor a name",
       not re.search(r"token|ssid|origin|name|pass|bearer", core))
    net = code_only(files["main/net/orb_net.c"])
    m = re.search(r'if \(vlen == 4 && !memcmp\(line, "INFO", 4\)\) \{([\s\S]*?)\n        return true;\n    \}', net)
    blk = m.group(1) if m else ""
    ck("glue: the serial door routes INFO", bool(m))
    ck("glue: the verb answers from the formatter", "orb_info_line(info, sizeof info," in blk and 'ESP_LOGI(TAG, "%s", info);' in blk)
    ck("glue: RAM facts only, no flash read on the verb's turn",
       blk != "" and not re.search(r"nvs_|fopen|orb_theme_scan\(|stat\(", blk))
    ck("glue: wifi= is the RAM credentials flag", "s_creds_stored" in blk)
    ck("glue: link= is the claim module's yes/no, never its origin",
       "orb_claim_linked()" in blk and not re.search(r"origin|token|ssid|s_name", blk))
    ck("glue: a setup boot reports the card as unknown (sd=0)", "const bool sd = !s_setup_boot && orb_sd_mounted();" in blk)
    ck("glue: hw is the base MAC, the id the claim call sends", "esp_read_mac(mac, ESP_MAC_BASE)" in blk)
    ck("glue: the credentials flag follows the boot read, the commit and the forget (a factory reset reboots)",
       "s_creds_stored = creds_in_flash;" in net and "if (e1 == ESP_OK) s_creds_stored = true;" in net and
       net.count("s_creds_stored = false;") == 1)
    claim = code_only(files["main/net/orb_claim.c"])
    ck("glue: orb_claim_linked answers only whether a record is held",
       re.search(r"bool orb_claim_linked\(void\) \{ return s_linked_origin\[0\] != '\\0'; \}", claim) is not None)
    # v1.9.16d W8a (bench D2): INFO's apps= was orb_app_rows(), the compiled rows included, so a
    # wiped orb in a setup boot read as "11 apps" on the site's /setup
    info_arm = net[net.find('if (vlen == 4 && !memcmp(line, "INFO", 4))'):]
    info_arm = info_arm[:info_arm.find("return true;")]
    ck("W8a INFO counts the installed card apps, never the whole row span",
       "(uint32_t)orb_app_card_count()" in info_arm and "orb_app_rows()" not in info_arm)
    ck("build: the formatter is in the component", '"net/orb_info_core.c"' in files["main/CMakeLists.txt"])
    studio = code_only(files["main/net/orb_studio.c"])
    ck("BF35 the line and the report read one gatherer: holds_of publishes its counts here",
       re.search(r"void orb_info_holds_counted\(int themes, uint32_t apps\);", studio) is not None and
       re.search(r"orb_info_holds_counted\(h->n_themes, \(uint32_t\)h->n_apps\);", studio) is not None)
    ck("BF35 the gatherer wins the line only from the snapshot, so the format itself stands",
       re.search(r"if \(s_counted_themes >= 0\) themes = \(uint32_t\)s_counted_themes;", core) is not None and
       '"ORB-INFO v=1 wifi=%d link=%d themes=%lu apps=%lu sd=%d "' in files["main/net/orb_info_core.c"])
    return fails


SOURCES = ["main/net/orb_info_core.c", "main/net/orb_net.c", "main/net/orb_claim.c", "main/net/orb_studio.c", "main/CMakeLists.txt"]

MUTANTS = [
    ("the key order swapped", CORE, "wifi=%d link=%d", "link=%d wifi=%d"),
    ("hw in upper case", CORE, '"hw=%02x:%02x:%02x:%02x:%02x:%02x"', '"hw=%02X:%02X:%02X:%02X:%02X:%02X"'),
    ("a cut line handed out", CORE, "    if (n < 0 || (size_t)n >= cap || n > ORB_INFO_LINE_MAX) {\n        out[0] = '\\0';\n        return -1;\n    }\n", ""),
    ("no MAC still answers", CORE, "    if (!mac) return -1;\n", "    static const uint8_t z[6];\n    if (!mac) mac = z;\n"),
    ("the origin on the line", "main/net/orb_net.c", "orb_claim_linked(),", "orb_claim_linked() && s_name[0],"),
    ("W8a the row span counted as apps again", "main/net/orb_net.c",
     "(uint32_t)orb_app_card_count(), sd, mac)", "(uint32_t)orb_app_rows(), sd, mac)"),
    ("the card read in a setup boot", "main/net/orb_net.c", "const bool sd = !s_setup_boot && orb_sd_mounted();", "const bool sd = orb_sd_mounted();"),
    ("the forget leaves wifi=1", "main/net/orb_net.c", "    const esp_err_t ec = nvs_commit(s_nvs);\n    s_creds_stored = false;\n",
     "    const esp_err_t ec = nvs_commit(s_nvs);\n"),
    # BF35 (docs/specs/v192-fw-design.md §4): the two counts come from the report's gatherer
    ("the gatherer's counts never reach the line", CORE,
     "    if (s_counted_themes >= 0) themes = (uint32_t)s_counted_themes;\n    if (s_counted_apps_ok)     apps = s_counted_apps;\n", ""),
    ("a busy card says zero themes on the line", CORE,
     "    if (themes >= 0) s_counted_themes = themes;", "    s_counted_themes = themes;"),
    ("the gatherer keeps its counts to itself", "main/net/orb_studio.c",
     "    orb_info_holds_counted(h->n_themes, (uint32_t)h->n_apps);\n", ""),
]


def main():
    files = {p: open(os.path.join(ROOT, p)).read() for p in SOURCES}
    try:
        exe = build()
    except RuntimeError as e:
        print(e)
        return 1
    fails = core_checks(exe) + lint_checks(files)
    for f in fails:
        print("FAIL", f)
    if fails:
        print("host_info_test: %d FAILED" % len(fails))
        return 1
    print("host_info_test: all checks pass")
    if "--mutations" in sys.argv:
        survived = []
        for name, path, old, new in MUTANTS:
            rel = os.path.relpath(path, ROOT) if os.path.isabs(path) else path
            src = open(os.path.join(ROOT, rel)).read()
            if src.count(old) != 1:
                print("MUTANT %r: its anchor is not unique in %s (%d)" % (name, rel, src.count(old)))
                survived.append(name)
                continue
            mutated = src.replace(old, new)
            try:
                if rel == "main/net/orb_info_core.c":
                    mf = core_checks(build(core_src=mutated)) + lint_checks(dict(files, **{rel: mutated}))
                else:
                    mf = core_checks(exe) + lint_checks(dict(files, **{rel: mutated}))
            except RuntimeError:
                print("mutant killed (no compile or harness aborted): %s" % name)
                continue
            if mf:
                print("mutant killed: %s (%d checks)" % (name, len(mf)))
            else:
                print("MUTANT SURVIVED: %s" % name)
                survived.append(name)
        if survived:
            print("host_info_test: %d mutants survived" % len(survived))
            return 1
        print("host_info_test: all %d mutants killed" % len(MUTANTS))
    return 0


if __name__ == "__main__":
    sys.exit(main())
