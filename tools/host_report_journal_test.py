#!/usr/bin/env python3
"""host_report_journal_test.py — the owed report's journal, on the host (v192 fw step 4).

docs/specs/v192-fw-4-report-journal.md: a delivery report whose POST did not land is written to
NVS before the attempt and lives until the site hears it; three tries and the debt is dropped,
once. The record's codec and its law live in main/net/orb_studio_core.c; this suite compiles
that file VERBATIM beside the same neighbours host_studio_test.py uses, and drives three things:

  round trip      - every record written reads back with the same fields, below the cap and at it;
  hostile records - a torn tail, extra bytes, a bad version, a NUL in a field, an id off the
                    grammar: refused, reported as owed-nothing, and deleted by the boot-load
                    mirror, which is what the glue does with a read it cannot trust;
  the cap         - tries: each failed attempt keeps the debt while a try is left, and the third
                    failure drops it - and a site that heard (204 or 404) clears even then.

The lints then pin the glue's hooks: journaled before the POST, settled by the answer, resent at
the three points the spec names, loaded at boot, and an unlinked orb owing nothing.

Run:  python3 tools/host_report_journal_test.py              (rc 0 = pass)
      python3 tools/host_report_journal_test.py --mutations  (prove the checks bite)
"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
NET = os.path.join(ROOT, "main", "net")
CORE = os.path.join(NET, "orb_studio_core.c")
GLUE = os.path.join(NET, "orb_studio.c")
JSON_C = os.path.join(ROOT, "main", "app", "orb_json.c")
CLAIM_C = os.path.join(NET, "orb_claim_core.c")

RAN = [0]
QUIET = "--quiet" in sys.argv

HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "orb_studio_core.h"

static int unhexb(const char *h, char *out, size_t cap)
{
    size_t n = strlen(h);
    if (n == 1 && h[0] == '-') { out[0] = 0; return 0; }
    if (n % 2 || n / 2 + 1 > cap) return -1;
    for (size_t i = 0; i < n / 2; i++) { unsigned v; if (sscanf(h + 2 * i, "%2x", &v) != 1) return -1; out[i] = (char)v; }
    out[n / 2] = 0;
    return (int)(n / 2);
}

int main(void)
{
    setvbuf(stdout, NULL, _IONBF, 0);
    static uint8_t buf[400];
    char ln[2000];
    while (fgets(ln, sizeof ln, stdin)) {
        char *p = strchr(ln, '\n'); if (p) *p = 0;
        if (ln[0] != '@') continue;
        char *op = ln + 1; char *sp = op + strspn(op, " "); op += strspn(op, " ");
        char *rest = op + strcspn(op, " "); if (*rest) *rest++ = 0; rest += strspn(rest, " ");
        (void)sp;
        if (!strcmp(op, "exit")) break;
        if (!strcmp(op, "w")) {            /* w <id> <outcome> <sent-hex|-> <themes> <apps> <tries> */
            char id[80], sh[600]; int oc = 0, th = 0, ap = 0, tr = 0;
            if (sscanf(rest, "%79s %d %599s %d %d %d", id, &oc, sh, &th, &ap, &tr) != 6) { puts("BAD"); continue; }
            orb_studio_rpt_t r; memset(&r, 0, sizeof r);
            snprintf(r.dl_id, sizeof r.dl_id, "%.64s", id); r.outcome = (uint8_t)oc;
            if (strcmp(sh, "-")) { char s[300]; if (unhexb(sh, s, sizeof s) < 0) { puts("BAD"); continue; }
                snprintf(r.sentence, sizeof r.sentence, "%.96s", s); }
            r.themes = (uint16_t)th; r.apps = (uint16_t)ap; r.tries = (uint8_t)tr;
            const size_t n = orb_studio_core_rpt_rec_write(&r, buf, sizeof buf);
            printf("W %u ", (unsigned)n); for (size_t i = 0; i < n; i++) printf("%02x", buf[i]); printf("-\n"); }
        else if (!strcmp(op, "r")) {       /* r <hex>: read the bytes back, hostile ones included */
            char hx6[800] = ""; char rb[400];
            if (sscanf(rest, "%799s", hx6) != 1 || unhexb(hx6, rb, sizeof rb) < 0) { puts("BAD"); continue; }
            orb_studio_rpt_t r; memset(&r, 0x5a, sizeof r);
            const bool ok = orb_studio_core_rpt_rec_read((const uint8_t *)rb, strlen(hx6) / 2, &r);
            printf("R %d %s %u %s %u %u %u\n", ok, ok && r.dl_id[0] ? r.dl_id : "-", ok ? r.outcome : 0u,
                   ok && r.sentence[0] ? r.sentence : "-", ok ? r.themes : 0u, ok ? r.apps : 0u, ok ? r.tries : 0u); }
        else if (!strcmp(op, "a")) {       /* a <tries> <heard>: what one answered attempt leaves owed */
            int tr = 0, heard = 0; if (sscanf(rest, "%d %d", &tr, &heard) != 2) { puts("BAD"); continue; }
            orb_studio_rpt_t r; memset(&r, 0, sizeof r); snprintf(r.dl_id, sizeof r.dl_id, "d1");
            r.tries = (uint8_t)tr;
            printf("A %d\n", orb_studio_core_rpt_after(&r, heard)); }
        else if (!strcmp(op, "d")) {       /* d <hex>: the boot-load mirror - a record that does not
                                                read is deleted, and a linked orb posts nothing off it */
            char hx6[800] = ""; char rb[400];
            if (sscanf(rest, "%799s", hx6) != 1 || unhexb(hx6, rb, sizeof rb) < 0) { puts("BAD"); continue; }
            orb_studio_rpt_t r; memset(&r, 0, sizeof r);
            const bool ok = orb_studio_core_rpt_rec_read((const uint8_t *)rb, strlen(hx6) / 2, &r);
            puts(ok ? "D keep" : "D delete"); }
        else { puts("BAD"); }
    }
    return 0;
}
"""


def build(core_src=None, strict=True):
    """Compile the core (or a mutated copy) plus the harness; the binary's path."""
    d = tempfile.mkdtemp(prefix="rpt-")
    core = os.path.join(d, "orb_studio_core.c")
    with open(core, "w") as f:
        f.write(core_src if core_src is not None else open(CORE).read())
    h = os.path.join(d, "harness.c")
    with open(h, "w") as f:
        f.write(HARNESS)
    exe = os.path.join(d, "journal")
    cmd = ["gcc", "-std=c11", "-O1", "-g", "-Wall", "-Wextra"] + (["-Werror"] if strict else []) + [
        "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-I", NET,
        "-I", os.path.join(ROOT, "main", "app"), "-o", exe, h, core, CLAIM_C, JSON_C]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("COMPILE failed:\n" + r.stderr[-3000:])
    return exe


class Journal:
    def __init__(self, exe):
        self.p = subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                  stderr=subprocess.DEVNULL if QUIET else None)

    def op(self, line):
        self.p.stdin.write("@ " + line + "\n")
        self.p.stdin.flush()
        out = self.p.stdout.readline().rstrip("\n")
        if not out:
            raise RuntimeError("harness died on: " + line[:120])
        return out

    def close(self):
        self.p.stdin.close()
        rc = self.p.wait()
        if rc != 0:
            raise RuntimeError("harness exited %d (a sanitizer report?)" % rc)


def hx(s):
    return "".join(f"{b:02x}" for b in s.encode())


FAILS = []


def ck(name, cond, extra=""):
    RAN[0] += 1
    if not cond:
        FAILS.append(name)
        print("FAIL", name, extra)


# ---- the codec, written and read and hostile -----------------------------------------------------

def core_checks(c):
    # round trip: below the cap, an empty sentence, a count-capped record
    m = re.match(r"W (\d+) ([0-9a-f]*)-$", c.op("w d1 1 " + hx("the card was busy") + " 3 12 1"))
    rec = bytes.fromhex(m.group(2)) if m and int(m.group(1)) else b""
    ck("write: a failed delivery's report is a record", len(rec) >= 10 and rec[0] == 1
       and rec[1] == 2 and rec[2:4] == b"d1")
    ck("read: it comes back field for field",
       c.op("r " + rec.hex()) == "R 1 d1 1 the card was busy 3 12 1", c.op("r " + rec.hex()))
    m2 = re.match(r"W (\d+) ([0-9a-f]*)-$", c.op("w d1 0 - 0 0 1"))
    rec2 = bytes.fromhex(m2.group(2)) if m2 and int(m2.group(1)) else b""
    ck("round trip: an ok report with no sentence is a record too",
       rec2 and c.op("r " + rec2.hex()) == "R 1 d1 0 - 0 0 1")
    m3 = re.match(r"W (\d+) ([0-9a-f]*)-$", c.op("w d1 1 " + hx("x" * 96) + " 65535 65535 3"))
    rec3 = bytes.fromhex(m3.group(2)) if m3 and int(m3.group(1)) else b""
    ck("cap: the longest sentence and the biggest counts ride whole, inside the key's 192",
       len(rec3) == 107 and c.op("r " + rec3.hex()) == "R 1 d1 1 " + "x" * 96 + " 65535 65535 3")
    # the writer's own refusals
    for bad, why in (("w d1 2 - 0 0 1", "an outcome past fail"), ("w d1 1 - 0 0 4", "tries past the drop")):
        ck("write refuses " + why, c.op(bad).split()[1] == "0")
    # hostile records: refused, nothing owed, and deleted at the boot mirror
    hostile = {"a torn tail": rec[:-2], "one byte short": rec[:-1], "an extra byte": rec + b"\x00",
               "a bad version": b"\x02" + rec[1:], "a NUL in the sentence": rec[:10] + b"\x00" + rec[11:],
               "a zero-length id": bytes([1, 0]) + rec[2:],
               "an id longer than the field": bytes([1, 99]) + rec[2:],
               "no grammar at all": b"\x01"}
    for why, blob in hostile.items():
        ck("read refuses " + why, c.op("r " + blob.hex()) == "R 0 - 0 - 0 0 0",
           c.op("r " + blob.hex()))
        ck("the boot mirror deletes " + why, c.op("d " + blob.hex()) == "D delete")
    ck("the boot mirror keeps a whole record", c.op("d " + rec.hex()) == "D keep")
    ck("an empty blob is refused and deleted", c.op("r -") == "R 0 - 0 - 0 0 0"
       and c.op("d -") == "D delete")
    # the law at the cap, and the drop exactly once
    ck("after: the site's ok clears, at one try", c.op("a 1 1") == "A 1")
    ck("after: an unheard failure keeps while a try is left", c.op("a 1 0") == "A 0"
       and c.op("a 2 0") == "A 0")
    ck("after: the third failed attempt drops the debt", c.op("a 3 0") == "A 2")
    ck("after: a heard site clears even at the cap", c.op("a 3 1") == "A 1")
    ck("after: past the cap is still the drop, never a revival", c.op("a 4 0") == "A 2")


def fn_body(src, needle):
    """The brace-balanced body of the first definition containing needle, or ''."""
    i = -1
    while True:                       # skip forward declarations: a definition's match is followed by {
        i = src.find(needle, i + 1)
        if i < 0:
            return ""
        j0 = src.find(chr(10), i)
        j = src.find("{", i)
        semi = src.find(";", i)
        if semi < 0 or j < semi:
            break
    j = src.find("{", i)
    k, d = j, 0
    while k < len(src):
        if src[k] == "{":
            d += 1
        elif src[k] == "}":
            d -= 1
            if d == 0:
                return src[i:k + 1]
        k += 1
    return ""


# ---- lints over the glue: the hooks the host cannot run ------------------------------------------

def lint_checks():
    glue = open(GLUE, encoding="utf-8").read()

    def defn(sig):
        i = glue.find(sig)
        return fn_body(glue, sig) if i >= 0 else ""

    ck("the key is one NVS blob on the studio's own partition, capped at the record's 192",
       '#define ST_KEY_REPORT    "rpt_pend"' in glue and
       "nvs_open_from_partition(ST_NVS_PARTITION, ST_NVS_NAMESPACE" in defn("static esp_err_t journal_put") and
       "uint8_t rec[ORB_STUDIO_RPT_REC_MAX];" in defn("static esp_err_t journal_put") and
       "nvs_set_blob(h, ST_KEY_REPORT, rec, n)" in glue and
       "nvs_erase_key(h, ST_KEY_REPORT)" in defn("static esp_err_t journal_put") and
       "#define ORB_STUDIO_RPT_REC_MAX     192" in open(os.path.join(NET, "orb_studio_core.h")).read())
    rp = defn("static int report(const orb_studio_report_t *r)")
    ck("the attempt is journaled before the POST and settled by the answer: 204 or 404 clears it",
       -1 < rp.find("journal_before(r, &rec)") < rp.find("orb_studio_core_report_body") <
       rp.find("journal_after(&rec,") and
       "c.status == 204 || c.status == 404" in rp[rp.find("journal_after"):])
    ck("a body that would not fit loses the outcome but not the debt: the degrade marks holds owed",
       "if (owed) journal_degrade();" in rp and
       "journal_wipe();" in defn("static void journal_degrade") and
       "orb_studio_core_holds_mark(&s_holds_dirty)" in defn("static void journal_degrade"))
    ck("only a delivery report on a linked orb is owed, and the poster waits for the flash write",
       "orb_studio_linked()" in defn("static bool journal_wants") and
       "dl_id[0] != '\\0'" in defn("static bool journal_wants") and
       -1 < defn("static bool journal_before").find("s_pend_report = true;") <
       defn("static bool journal_before").find("radio_turn_wait()"))
    ja = defn("static void journal_after")
    ck("the third failed post drops the debt, once, in the exact words",
       'ESP_LOGW(TAG, "owed report for %s dropped", rec->dl_id);' in ja and
       ja.count("journal_wipe();") == 1 and "ORB_STUDIO_RPT_KEEP" in ja)
    ck("the attempt in flight is counted before the POST, so flash always says how many there were",
       "s_rpt.tries" in defn("static bool journal_before") and
       "rec->tries = 1;" in defn("static bool journal_before"))
    ck("(a) a session that opened resends the debt once its own work is done",
       "report_owed();" in defn("static void session_open(void)") and
       -1 < defn("static void session_open(void)").find("prompt();") <
       defn("static void session_open(void)").find("report_owed();"))
    ck("(c) a failed post is retried once in the same session, at the delivery block's end",
       "report_owed();" in defn("static void session_poll(void)"))
    ck("(b) the check-in resends over the client its dial already opened, at the point it gives it back",
       "report_owed_over(h)" in defn("static void checkin(void)"))
    ck("a leftover record is read at boot: kept whole on a linked orb, erased otherwise",
       "nvs_get_blob(h, ST_KEY_REPORT" in glue and
       "orb_studio_core_rpt_rec_read(jr, jn, &rec) && orb_studio_linked()" in glue and
       "nvs_erase_key(h, ST_KEY_REPORT) == ESP_OK" in glue)
    ck("an unlinked orb owes nothing: the resend degrades a stale debt and posts no report",
       "if (!orb_studio_linked()) { journal_degrade(); return; }" in defn("static void report_owed"))
    ck("the flash write and the erase run only on the radio task, which wakes the waiting poster",
       "journal_put" in defn("void orb_studio_nvs_on_radio") and
       "s_pend_report" in defn("void orb_studio_nvs_on_radio") and
       "nvs_" not in defn("static bool journal_before") and "nvs_" not in rp)


# ---- --mutations: prove the checks watch ---------------------------------------------------------

MUTANTS = [
    ("drop at the second failure, not the third",
     "r->tries >= ORB_STUDIO_RPT_TRIES_MAX", "r->tries >= 2"),
    ("the reader believes any version byte",
     "b[0] != RPT_REC_VER", "false"),
    ("the reader ignores bytes past the tail",
     "at != n", "at > n"),
    ("the reader believes a NUL inside a field",
     "if (strlen(out) != k) return false;", "if (false) return false;"),
    ("a heard site does not clear the capped record",
     "if (heard) return ORB_STUDIO_RPT_CLEAR;", "if (heard && r->tries < 3) return ORB_STUDIO_RPT_CLEAR;"),
]


def mutations():
    src = open(CORE, encoding="utf-8").read()
    for name, old, new in MUTANTS:
        n = src.count(old)
        if n < 1:
            print("FAIL the mutant anchor is gone:", name)
            continue
        try:
            exe = build(src.replace(old, new), strict=False)
        except RuntimeError:
            print("  ok  %-45s does not even compile" % name)
            continue
        del FAILS[:]
        core_checks(Journal(exe))
        print(("  ok  " if FAILS else "FAIL") + " %-45s %s" % (name, "caught" if FAILS else "SURVIVED"))
        if not FAILS:
            sys.exit(1)


if __name__ == "__main__":
    mut = "--mutations" in sys.argv
    if not mut:
        c = Journal(build())
        try:
            core_checks(c)
        finally:
            c.close()
        lint_checks()
        if FAILS:
            print("host_report_journal_test: %d of %d checks FAILED" % (len(FAILS), RAN[0]))
            sys.exit(1)
        print("host_report_journal_test: all %d checks pass" % RAN[0])
    else:
        mutations()
