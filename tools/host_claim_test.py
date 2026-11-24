#!/usr/bin/env python3
"""host_claim_test.py — the cable claim (docs/specs/o1-claim-design.md), on host gcc.

main/net/orb_claim_core.c is every decision the claim makes: the serial door's line guard,
the CLAIM verb and its window, the origin's grammar, the RAM-only state machine, the claim
call's body, the judgement of each answer (retries included) and the one NVS record. It is
pure C with the clock passed in, so it is compiled VERBATIM here beside main/app/orb_json.c
(the tokenizer it reads answers with) and a harness that drives every hostile case of the
spec's §11 table — no radio, no site.

The lints then pin what a host build cannot see: the glue (orb_claim.c) never names the
token in a log or print call; no LAN handler reaches the claim; the dev-only http option is
off by default and absent from sdkconfig.defaults; the serial door routes CLAIM and FLASHING
and drops oversize lines through the guard; the window is the first-boot latch or the menu's
physical press; a setup boot's reboot waits for a claim in flight. --mutations proves the
checks bite.

O4 (orb-os-net docs/specs/o4-ownership-design.md §5, docs/specs/o4-takeover-design.md): the core's
takeover — the site's offer on a 409, the ask only with this server's record and never in a setup
boot, ASKING's answers to the door, a press turning it into the takeover call with its own clock,
a 401 read as owned, the resetContent flag — and the glue's: CLAIM-CONFIRM before K1's knob card,
the token read on the radio task only for the origin called, sent only as the takeover's
Authorization and wiped after, never logged; the reset taken from a committed record and posted
after the result line; the theme module's one-job reset.

Run:  python3 tools/host_claim_test.py              (rc 0 = pass)
      python3 tools/host_claim_test.py --mutations  (also prove the checks bite)
"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
NET = os.path.join(ROOT, "main", "net")
CORE = os.path.join(NET, "orb_claim_core.c")
JSON = os.path.join(ROOT, "main", "app", "orb_json.c")

HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "orb_claim_core.h"

static orb_claim_sm_t sm;
static orb_serial_guard_t guard;

static int unhexb(const char *h, unsigned char *out, size_t cap)
{
    size_t n = strlen(h);
    if (n == 1 && h[0] == '-') return 0;
    if (n % 2 || n / 2 > cap) return -1;
    for (size_t i = 0; i < n / 2; i++) { unsigned v; if (sscanf(h + 2 * i, "%2x", &v) != 1) return -1; out[i] = (unsigned char)v; }
    return (int)(n / 2);
}

/* One op per stdin line; every answer is one stdout line. */
int main(void)
{
    static char ln[8192];
    static unsigned char buf[4096];
    orb_claim_core_init(&sm);
    while (fgets(ln, sizeof ln, stdin)) {
        ln[strcspn(ln, "\n")] = 0;
        char op = ln[0];
        const char *a = ln + (ln[0] && ln[1] ? 2 : 1);
        if (op == 'G') {                                  /* G <cap> <hex of the fgets bytes> */
            unsigned cap; char hx[8192];
            if (sscanf(a, "%u %8191s", &cap, hx) != 2) { puts("BAD"); continue; }
            int n = unhexb(hx, buf, sizeof buf - 1); if (n < 0) { puts("BAD"); continue; }
            buf[n] = 0;
            bool warn = false;
            const bool d = orb_serial_guard_feed(&guard, (const char *)buf, cap, &warn);
            printf("GUARD %d %d\n", d, warn);
        } else if (op == 'L') {                           /* L <now> <win> <http> <operand> */
            long long now; int win, http, off = 0;
            if (sscanf(a, "%lld %d %d%n", &now, &win, &http, &off) < 3) { puts("BAD"); continue; }
            const char *opnd = a + off + (a[off] == ' ');   /* exactly one separator: the rest is the operand */
            const char *r = orb_claim_core_line(&sm, opnd, win, http, now);
            printf("%s|%d|%s|%s\n", r, sm.state, sm.code, sm.origin);
        } else if (op == 'N') {                           /* N <now> <win>: a NULL operand */
            long long now; int win;
            sscanf(a, "%lld %d", &now, &win);
            printf("%s|%d\n", orb_claim_core_line(&sm, NULL, win, 0, now), sm.state);
        } else if (op == 'S') {
            long long now; int leased; sscanf(a, "%lld %d", &now, &leased);
            const bool r = orb_claim_core_start(&sm, leased, now);
            printf("START %d %d\n", r, sm.state);
        } else if (op == 'E') {
            long long now; sscanf(a, "%lld", &now);
            const bool r = orb_claim_core_expire(&sm, now);
            printf("EXPIRE %d %d %d\n", r, sm.state, sm.code[0] == 0);
        } else if (op == 'F') {
            orb_claim_core_finish(&sm);
            printf("FINISH %d %d %d\n", sm.state, sm.code[0] == 0, sm.origin[0] == 0);
        } else if (op == 'K') {
            printf("BUSY %d\n", orb_claim_core_busy(&sm));
        } else if (op == 'O') {                           /* O <http> <hex origin> */
            int http; char hx[512]; if (sscanf(a, "%d %511s", &http, hx) != 2) { puts("BAD"); continue; }
            int n = unhexb(hx, buf, sizeof buf - 1); if (n < 0) { puts("BAD"); continue; }
            buf[n] = 0;
            printf("ORIGIN %d\n", orb_claim_origin_ok((const char *)buf, http));
        } else if (op == 'B') {                           /* B <cap> <code> <hex fw> */
            unsigned cap; char code[80], hx[512];
            if (sscanf(a, "%u %79s %511s", &cap, code, hx) != 3) { puts("BAD"); continue; }
            int n = unhexb(hx, buf, sizeof buf - 1); if (n < 0) { puts("BAD"); continue; }
            buf[n] = 0;
            static const unsigned char mac[6] = { 0x34, 0x85, 0x18, 0xaa, 0xbb, 0x01 };
            char out[1024];
            const int r = orb_claim_core_body(out, cap, code, mac, (const char *)buf);
            if (r < 0) puts("BODY -1"); else printf("BODY %d %s\n", r, out);
        } else if (op == 'A' || op == 'J') {              /* A <status> <over> <hex body>
                                                           * J <transport> <status> <over> <retry_after> <now> <hex body> */
            int status = 0, over = 0, tr = 0; unsigned ra = 0; long long now = 0; char hx[8192];
            int got = op == 'A' ? sscanf(a, "%d %d %8191s", &status, &over, hx)
                                : sscanf(a, "%d %d %d %u %lld %8191s", &tr, &status, &over, &ra, &now, hx);
            if (got != (op == 'A' ? 3 : 6)) { puts("BAD"); continue; }
            int n = unhexb(hx, buf, sizeof buf - 1); if (n < 0) { puts("BAD"); continue; }
            orb_claim_link_t link; memset(&link, 0x5a, sizeof link);
            uint32_t retry = 0;
            const char *w = op == 'A' ? orb_claim_core_answer(status, (const char *)buf, (size_t)n, over, &link)
                                      : orb_claim_core_judge(&sm, tr, status, (const char *)buf, (size_t)n, over, ra, now, &link, &retry);
            if (w) printf("FAIL %s|%d|%d\n", w, retry, link.token[0] == 0 || (unsigned char)link.token[0] == 0x5a);
            else if (retry) printf("RETRY %u\n", retry);
            else printf("OK %s|%s|%s\n", link.id, link.token, link.origin);
        } else if (op == 'H') {                           /* H <status> <over> <hex body> (B12) */
            int status = 0, over = 0; char hx[8192];
            if (sscanf(a, "%d %d %8191s", &status, &over, hx) != 3) { puts("BAD"); continue; }
            int n = unhexb(hx, buf, sizeof buf - 1); if (n < 0) { puts("BAD"); continue; }
            orb_claim_link_t link; memset(&link, 0x5a, sizeof link);
            bool rs = true, fg = true;
            const char *w = orb_claim_core_handover(status, (const char *)buf, (size_t)n, over, &link, &rs, &fg);
            const bool zeroed = link.token[0] == 0 && link.id[0] == 0;
            if (w) printf("HFAIL %s|%d|%d|%d\n", w, zeroed, rs, fg);
            else printf("HOK %s|%s|%d|%d\n", link.id, link.token, rs, fg);
        } else if (op == 'W') {                           /* W <origin> <id> <token> */
            orb_claim_link_t l; memset(&l, 0, sizeof l);
            if (sscanf(a, "%63s %64s %48s", l.origin, l.id, l.token) != 3) { puts("BAD"); continue; }
            unsigned char rec[ORB_CLAIM_REC_MAX];
            const size_t n = orb_claim_rec_write(&l, rec, sizeof rec);
            printf("REC %zu ", n);
            for (size_t i = 0; i < n; i++) printf("%02x", rec[i]);
            puts("");
        } else if (op == 'R') {                           /* R <hex record> */
            char hx[1024]; if (sscanf(a, "%1023s", hx) != 1) { puts("BAD"); continue; }
            int n = unhexb(hx, buf, sizeof buf); if (n < 0) { puts("BAD"); continue; }
            orb_claim_link_t l;
            const bool ok = orb_claim_rec_read(buf, (size_t)n, &l);
            printf("READ %d %s|%s|%s\n", ok, l.origin, l.id, l.token);
        } else if (op == 'Q') {                           /* Q <hex linked origin | -> <setup boot> (O4) */
            char hx[512]; int setup = 0;
            if (sscanf(a, "%511s %d", hx, &setup) != 2) { puts("BAD"); continue; }
            int n = unhexb(hx, buf, sizeof buf - 1); if (n < 0) { puts("BAD"); continue; }
            buf[n] = 0;
            const bool r = orb_claim_core_ask(&sm, n ? (const char *)buf : NULL, setup);
            printf("ASK %d %d\n", r, sm.state);
        } else if (op == 'Y') {                           /* Y <yes> <now> (O4) */
            int yes; long long now;
            if (sscanf(a, "%d %lld", &yes, &now) != 2) { puts("BAD"); continue; }
            const bool r = orb_claim_core_answered(&sm, yes, now);
            printf("ANSWERED %d %d %d %lld\n", r, sm.state, sm.takeover, (long long)sm.call_us);
        } else if (op == 'X') {                           /* X <hex key> <hex body> (O4) */
            char hk[128], hx[8192];
            if (sscanf(a, "%127s %8191s", hk, hx) != 2) { puts("BAD"); continue; }
            unsigned char key[64];
            int k = unhexb(hk, key, sizeof key - 1); if (k < 0) { puts("BAD"); continue; }
            key[k] = 0;
            int n = unhexb(hx, buf, sizeof buf - 1); if (n < 0) { puts("BAD"); continue; }
            printf("FLAG %d\n", orb_claim_core_flag((const char *)buf, (size_t)n, (const char *)key));
        } else if (op == 'M') {                           /* M: the O4 flags of the machine */
            printf("SM %d %d %d %d\n", sm.state, sm.offered, sm.takeover, sm.reset);
        } else {
            puts("BAD");
        }
        fflush(stdout);
    }
    return 0;
}
"""


def build(core_src=None, out_dir=None, strict=True):
    """Compile the core (or a mutated copy) + orb_json + the harness; the binary's path.
    A mutant builds without -Werror, so it is judged by what it does, not by a warning."""
    d = out_dir or tempfile.mkdtemp(prefix="claim-")
    core = os.path.join(d, "orb_claim_core.c")
    with open(core, "w") as f:
        f.write(core_src if core_src is not None else open(CORE).read())
    h = os.path.join(d, "harness.c")
    with open(h, "w") as f:
        f.write(HARNESS)
    exe = os.path.join(d, "claim")
    cmd = ["gcc", "-std=c11", "-O1", "-g", "-Wall", "-Wextra"] + (["-Werror"] if strict else []) + ["-fsanitize=address,undefined",
           "-fno-sanitize-recover=all", "-I", NET, "-I", os.path.join(ROOT, "main", "app"),
           "-o", exe, h, core, JSON]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("COMPILE failed:\n" + r.stderr[-3000:])
    return exe


class Claim:
    """One harness process: the state machine persists across ops."""

    def __init__(self, exe):
        self.p = subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def op(self, line):
        self.p.stdin.write(line + "\n")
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
    return (s.encode() if isinstance(s, str) else s).hex() or "-"


CODE = "0123456789abcdef0123456789abcdef"
CODE2 = "fedcba9876543210fedcba9876543210"
ORIGIN = "https://test.theorb.studio"
TOKEN = "orbd." + "A" * 20 + "b" * 20 + "-_9"
OKBODY = '{"orb":{"id":"cm3x9k2l40000abcd","name":"Kitchen orb"},"token":"%s"}' % TOKEN
MIN = 60 * 1000000
ORB_HELD = 10 * MIN


def core_checks(exe):
    """Every core case of the spec's §11 table. Returns a list of failed check names."""
    fails = []

    def ck(name, ok):
        if not ok:
            fails.append(name)

    c = Claim(exe)
    try:
        # ---- A1: the line guard ----
        cap = 528
        ck("A1 a short line dispatches", c.op("G %d %s" % (cap, hx("PING\n"))) == "GUARD 1 0")
        ck("A1 a line exactly at the buffer (526 + newline) dispatches",
           c.op("G %d %s" % (cap, hx("X" * 526 + "\n"))) == "GUARD 1 0")
        ck("A1 a full buffer with no newline is dropped, warned once",
           c.op("G %d %s" % (cap, hx("CLAIM " + "a" * 521))) == "GUARD 0 1")
        ck("A1 its middle fragment is dropped, not warned again",
           c.op("G %d %s" % (cap, hx("b" * 527))) == "GUARD 0 0")
        ck("A1 its tail (ending in the newline) is dropped too",
           c.op("G %d %s" % (cap, hx("PROV 41 42\n"))) == "GUARD 0 0")
        ck("A1 the next line reads normally", c.op("G %d %s" % (cap, hx("PING\n"))) == "GUARD 1 0")
        ck("A1 a newline-only line dispatches (the reader skips it as empty)",
           c.op("G %d %s" % (cap, hx("\n"))) == "GUARD 1 0")
        ck("A1 a final line with no newline that did not fill the buffer dispatches",
           c.op("G %d %s" % (cap, hx("PING"))) == "GUARD 1 0")

        # ---- A4: the window first ----
        ok_line = "%s %s" % (CODE, hx(ORIGIN))
        r = c.op("L 0 0 0 %s" % ok_line)
        ck("A4 a closed window refuses a valid line, nothing held", r.startswith("CLAIM-NAK not-in-setup|0|"))
        ck("A4 a closed window answers the same to garbage", c.op("L 0 0 0 zz").startswith("CLAIM-NAK not-in-setup|0"))
        ck("A4 a NULL operand behind a closed window", c.op("N 0 0") == "CLAIM-NAK not-in-setup|0")
        ck("A2 a NULL operand in the window", c.op("N 0 1") == "CLAIM-NAK bad-code|0")

        # ---- A2: fields ----
        for name, operand, want in [
            ("no fields", "", "bad-code"),
            ("one field", CODE, "bad-code"),
            ("31-char code", CODE[:31] + " " + hx(ORIGIN), "bad-code"),
            ("33-char code", CODE + "0 " + hx(ORIGIN), "bad-code"),
            ("uppercase hex code", CODE.upper() + " " + hx(ORIGIN), "bad-code"),
            ("a leading space", " " + ok_line, "bad-code"),
            ("three fields", ok_line + " 00", "bad-origin"),
            ("two spaces between", CODE + "  " + hx(ORIGIN), "bad-origin"),
            ("odd-length origin hex", CODE + " " + hx(ORIGIN)[:-1], "bad-origin"),
            ("bad nibble", CODE + " " + hx(ORIGIN)[:-2] + "zz", "bad-origin"),
            ("dash as origin", CODE + " -", "bad-origin"),
            ("empty origin", CODE + " ", "bad-origin"),
            ("a NUL byte in the origin", CODE + " " + hx(b"https://a\x00b.example"), "bad-origin"),
            ("http in a release build", CODE + " " + hx("http://test.theorb.studio"), "bad-origin"),
        ]:
            r = c.op("L 0 1 0 %s" % operand)
            ck("A2 %s -> %s" % (name, want), r.startswith("CLAIM-NAK %s|0|" % want))

        # ---- A3: origins ----
        for o, http, want in [
            (ORIGIN, 0, 1), ("https://orbs.orb-studio.net", 0, 1), ("https://a.b:8443", 0, 1),
            ("https://localhost", 0, 1), ("https://192.168.2.10:443", 0, 1), ("HTTPS://x.y", 0, 0),
            ("https://Test.TheOrb.Studio", 0, 1),
            ("http://test.theorb.studio", 0, 0), ("http://test.theorb.studio", 1, 1),
            ("ftp://x.y", 1, 0), ("https://u@x.y", 0, 0), ("https://x.y/", 0, 0), ("https://x.y/p", 0, 0),
            ("https://x.y?q", 0, 0), ("https://x.y#f", 0, 0), ("https://x.y:0", 0, 0),
            ("https://x.y:65535", 0, 1), ("https://x.y:65536", 0, 0), ("https://x.y:123456", 0, 0),
            ("https://x.y:", 0, 0), ("https://", 0, 0), ("https://:443", 0, 0), ("https://a..b", 0, 0),
            ("https://a.b.", 0, 0), ("https://-a.b", 0, 0), ("https://a-.b", 0, 0), ("https://.a", 0, 0),
            ("https://a_b.c", 0, 0), ("https://x.y:+80", 0, 0), ("https:// x.y", 0, 0),
            ("https://" + "a" * 55, 0, 1), ("https://" + "a" * 56, 0, 0),
        ]:
            ck("A3 origin %r http=%d -> %d" % (o[:40], http, want), c.op("O %d %s" % (http, hx(o))) == "ORIGIN %d" % want)
        r = c.op("L 0 1 1 %s %s" % (CODE, hx("http://dev.local:3000")))
        ck("A3 the dev option lets http through the verb", r.startswith("CLAIM-ACK|1|"))
        c.op("F")

        # ---- A5: the state machine ----
        r = c.op("L 1000 1 0 %s %s" % (CODE, hx("https://Test.TheOrb.Studio")))
        ck("A5 IDLE takes a valid line: ACK, HELD, origin stored lowercase",
           r == "CLAIM-ACK|1|%s|https://test.theorb.studio" % CODE)
        ck("A5 HELD is busy", c.op("K") == "BUSY 1")
        ck("A5 the same line again while HELD: ACK", c.op("L 2000 1 0 %s %s" % (CODE, hx(ORIGIN))).startswith("CLAIM-ACK|1|" + CODE))
        ck("A5 no lease: no call", c.op("S 3000 0") == "START 0 1")
        r = c.op("L 4000 1 0 %s %s" % (CODE2, hx(ORIGIN)))
        ck("A5 a different code while HELD replaces it", r.startswith("CLAIM-ACK|1|" + CODE2))
        ck("A5 the lease starts the call", c.op("S 5000 1") == "START 1 2")
        ck("A5 the same line while CALLING: ACK, still CALLING",
           c.op("L 6000 1 0 %s %s" % (CODE2, hx(ORIGIN))).startswith("CLAIM-ACK|2|" + CODE2))
        ck("A5 a different code while CALLING: busy, the held one kept",
           c.op("L 7000 1 0 %s %s" % (CODE, hx(ORIGIN))).startswith("CLAIM-NAK busy|2|" + CODE2))
        ck("A5 the same code at another origin while CALLING: busy",
           c.op("L 7000 1 0 %s %s" % (CODE2, hx("https://other.example"))).startswith("CLAIM-NAK busy|2|"))
        ck("A5 a closed window while CALLING still says not-in-setup",
           c.op("L 7000 0 0 %s %s" % (CODE2, hx(ORIGIN))).startswith("CLAIM-NAK not-in-setup|2|"))
        ck("A5 a CALLING claim does not expire", c.op("E %d" % (5000 + 11 * MIN)).startswith("EXPIRE 0 2"))
        ck("A5 finish: IDLE, code and origin wiped", c.op("F") == "FINISH 0 1 1")
        ck("A5 IDLE is not busy", c.op("K") == "BUSY 0")

        # ---- A6: a held code's ten minutes ----
        c.op("L 0 1 0 %s" % ok_line)
        ck("A6 at 9:59 the code is still held", c.op("E %d" % (10 * MIN - 1000000)) == "EXPIRE 0 1 0")
        ck("A6 at 10:00 it is dropped and wiped", c.op("E %d" % (10 * MIN)) == "EXPIRE 1 0 1")
        c.op("L 0 1 0 %s" % ok_line)
        ck("A6 a lease after the ten minutes starts no call", c.op("S %d 1" % (10 * MIN)) == "START 0 1")
        c.op("F")

        # ---- A16: the body ----
        r = c.op("B 192 %s %s" % (CODE, hx("v1.9.0+c28fc13")))
        ck("A16 the body is exactly the four keys",
           r == 'BODY %d {"code":"%s","hardwareId":"34:85:18:aa:bb:01","board":"esp32s3","firmware":"v1.9.0+c28fc13"}'
           % (len('{"code":"%s","hardwareId":"34:85:18:aa:bb:01","board":"esp32s3","firmware":"v1.9.0+c28fc13"}' % CODE), CODE))
        r = c.op("B 192 %s %s" % (CODE, hx('v1"x\\\x01')))
        ck("A16 a hostile stamp is escaped, never breaks the object", '"firmware":"v1\\"x\\\\\\u0001"}' in r)
        ck("A16 a body that does not fit is refused", c.op("B 40 %s %s" % (CODE, hx("v1.9.0"))) == "BODY -1")
        ck("A16 a bad code builds no body", c.op("B 192 %s %s" % (CODE.upper(), hx("v1.9.0"))) == "BODY -1")

        # ---- A9-A12: answers ----
        def ans(status, body, over=0):
            return c.op("A %d %d %s" % (status, over, hx(body)))

        r = ans(200, OKBODY)
        ck("A10 the site's answer is accepted", r == "OK cm3x9k2l40000abcd|%s|" % TOKEN)
        ck("A10 unknown fields, top and nested, objects and arrays, are dropped",
           ans(200, '{"v":2,"session":{"until":"x","deep":[1,{"a":[]}]},"orb":{"x":[1,2],"id":"abc","name":"n","m":{}},'
                    '"token":"%s","tail":[{"token":"no"}]}' % TOKEN) == "OK abc|%s|" % TOKEN)
        ck("A10 white space after the object is fine", ans(200, OKBODY + " \r\n\t").startswith("OK "))
        for name, body in [
            ("not JSON", "<html>502</html>"), ("an array", "[" + OKBODY + "]"), ("a string", '"x"'),
            ("trailing bytes", OKBODY + "x"), ("two objects", OKBODY + OKBODY), ("empty", ""),
            ("truncated", OKBODY[:-1]), ("no token", '{"orb":{"id":"abc"}}'), ("no orb", '{"token":"%s"}' % TOKEN),
            ("no id", '{"orb":{"name":"x"},"token":"%s"}' % TOKEN),
            ("a second token", '{"orb":{"id":"abc"},"token":"%s","token":"%s"}' % (TOKEN, TOKEN)),
            ("a second orb", '{"orb":{"id":"abc"},"orb":{"id":"abd"},"token":"%s"}' % TOKEN),
            ("a second id", '{"orb":{"id":"abc","id":"abd"},"token":"%s"}' % TOKEN),
            ("token 42 chars", OKBODY.replace(TOKEN, TOKEN[:-1])), ("token 44 chars", OKBODY.replace(TOKEN, TOKEN + "a")),
            ("token without orbd.", OKBODY.replace(TOKEN, "orbx." + TOKEN[5:])), ("token with =", OKBODY.replace(TOKEN, TOKEN[:-1] + "=")),
            ("token as a number", '{"orb":{"id":"abc"},"token":5}'), ("token null", '{"orb":{"id":"abc"},"token":null}'),
            ("id with a space", OKBODY.replace("cm3x9k2l40000abcd", "a b")), ("id with a quote", OKBODY.replace("cm3x9k2l40000abcd", 'a\\"b')),
            ("id 65 chars", OKBODY.replace("cm3x9k2l40000abcd", "a" * 65)), ("id empty", OKBODY.replace("cm3x9k2l40000abcd", "")),
            ("id with a NUL escape", OKBODY.replace("cm3x9k2l40000abcd", "abc\\u0000evil")),
            ("token with a NUL escape", OKBODY.replace(TOKEN, TOKEN[:10] + "\\u0000" + TOKEN[16:])),
            ("orb as a string", '{"orb":"abc","token":"%s"}' % TOKEN), ("orb as an array", '{"orb":["abc"],"token":"%s"}' % TOKEN),
            ("a 32-deep nest", '{"x":' + "[" * 32 + "]" * 32 + ',"orb":{"id":"abc"},"token":"%s"}' % TOKEN),
            ("a key too long to be token", '{"orb":{"id":"abc"},"tokenXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX":"%s"}' % TOKEN),
        ]:
            r = ans(200, body)
            ck("A9/A11 %s -> server, the token not kept" % name, r == "FAIL server|0|1")
        ck("A9 a body over 1024 B (the sink's flag) -> server", ans(200, OKBODY, over=1) == "FAIL server|0|1")
        ck("A9 a body of 1025 B, unflagged -> server", ans(200, OKBODY[:-1] + " " * (1025 - len(OKBODY)) + "}") == "FAIL server|0|1")
        ck("A9 a body of exactly 1024 B with padding is read", ans(200, OKBODY[:-1] + " " * (1024 - len(OKBODY)) + "}").startswith("OK "))
        err = lambda w: '{"error":"%s","message":"x"}' % w
        for st, body, want in [
            (403, err("claim_invalid"), "invalid"), (410, err("claim_used"), "used"), (410, err("claim_expired"), "expired"),
            (410, "junk", "expired"), (409, err("orb_owned"), "owned"), (409, err("orb_limit"), "limit"),
            (409, '{"message":"x","nested":{"error":"orb_limit"}}', "owned"), (409, "", "owned"),
            (429, err("throttled"), "busy"), (400, err("bad_request"), "refused"), (400, err("unknown_field"), "refused"),
            (413, err("too_large"), "refused"), (415, err("json_only"), "refused"), (500, "oops", "server"),
            (502, "", "server"), (503, err("x"), "server"), (302, "", "server"), (301, "", "server"),
            (401, "", "server"), (404, "", "server"), (201, OKBODY, "server"), (0, "", "server"),
        ]:
            ck("A12 status %d %s -> %s" % (st, body[:20], want), ans(st, body) == "FAIL %s|0|1" % want)
        ck("A12 a 409 whose error hides past the 1 KiB flag reads as owned", ans(409, err("orb_limit"), over=1) == "FAIL owned|0|1")

        # ---- A8, A12: the judge and its retries ----
        def judge(tr, st, body="", over=0, ra=0, now=0):
            return c.op("J %d %d %d %d %d %s" % (tr, st, over, ra, now, hx(body)))
        c.op("L 0 1 0 %s" % ok_line)
        c.op("S 0 1")
        ck("A8 a TLS failure is tls, never retried", judge(2, 0) == "FAIL tls|0|1")
        c.op("F"); c.op("L 0 1 0 %s" % ok_line); c.op("S 0 1")
        ck("A12 a connect that sent nothing is retried once after 3 s", judge(1, 0) == "RETRY 3000")
        ck("A12 the second connect failure is no-internet", judge(1, 0, now=3000000) == "FAIL no-internet|0|1")
        c.op("F"); c.op("L 0 1 0 %s" % ok_line); c.op("S 0 1")
        ck("A12 a request sent with no answer is never re-sent", judge(3, 0) == "FAIL no-internet|0|1")
        c.op("F"); c.op("L 0 1 0 %s" % ok_line); c.op("S 0 1")
        ck("A12 no memory is orb-error", judge(4, 0) == "FAIL orb-error|0|1")
        c.op("F"); c.op("L 0 1 0 %s" % ok_line); c.op("S 0 1")
        ck("A12 429 with Retry-After 7 waits 7 s", judge(0, 429, err("throttled"), ra=7) == "RETRY 7000")
        ck("A12 429 with no Retry-After waits 5 s", judge(0, 429, err("throttled"), now=7000000) == "RETRY 5000")
        ck("A12 a third 429 gives up as busy", judge(0, 429, err("throttled"), ra=1, now=12000000) == "FAIL busy|0|1")
        c.op("F"); c.op("L 0 1 0 %s" % ok_line); c.op("S 0 1")
        ck("A12 a Retry-After of an hour is capped at 30 s", judge(0, 429, "", ra=3600) == "RETRY 30000")
        c.op("F"); c.op("L 0 1 0 %s" % ok_line); c.op("S 0 1")
        ck("A12 a 429 whose wait would pass the 90 s deadline gives up",
           judge(0, 429, "", ra=30, now=61 * 1000000) == "FAIL busy|0|1")
        ck("A12 a connect retry past the deadline gives up", judge(1, 0, now=88 * 1000000) == "FAIL no-internet|0|1")
        c.op("F"); c.op("L 0 1 0 %s %s" % (CODE, hx("https://Orbs.Example:8443"))); c.op("S 0 1")
        ck("A16 success carries the held origin into the record",
           judge(0, 200, OKBODY) == "OK cm3x9k2l40000abcd|%s|https://orbs.example:8443" % TOKEN)
        c.op("F")
        c.op("L 0 1 0 %s" % ok_line); c.op("S 0 1")
        ck("A7 a replayed code (410 claim_used) -> used", judge(0, 410, err("claim_used")) == "FAIL used|0|1")
        c.op("F")

        # ---- O4: the takeover (o4-ownership-design §5.1) ----
        def fresh(now=0):
            c.op("F"); c.op("L %d 1 0 %s" % (now, ok_line)); c.op("S %d 1" % now)
        own = '{"error":"orb_owned","message":"x","takeover":true}'
        fresh()
        ck("T1 a 409 orb_owned with takeover:true is owned, the offer noted",
           judge(0, 409, own) == "FAIL owned|0|1" and c.op("M") == "SM 2 1 0 0")
        fresh()
        ck("T1 a 409 orb_owned without the field is no offer", judge(0, 409, err("orb_owned")) == "FAIL owned|0|1" and c.op("M") == "SM 2 0 0 0")
        for name, body in [("takeover:false", own.replace("true", "false")), ('takeover:"true"', own.replace("true", '"true"')),
                           ("takeover:1", own.replace("true", "1")), ("nested", '{"error":"orb_owned","x":{"takeover":true}}'),
                           ("twice", own[:-1] + ',"takeover":true}'), ("a NUL escape", own[:-1] + ',"m":"\\u0000"}'),
                           ("trailing bytes", own + "x")]:
            fresh()
            judge(0, 409, body)
            ck("T1 %s is no offer" % name, c.op("M") == "SM 2 0 0 0")
        fresh()
        ck("T1 a 409 orb_limit never offers", judge(0, 409, '{"error":"orb_limit","takeover":true}') == "FAIL limit|0|1" and c.op("M") == "SM 2 0 0 0")
        fresh()
        judge(0, 409, own, over=1)
        ck("T1 an offer past the 1 KiB flag is no offer", c.op("M") == "SM 2 0 0 0")

        fresh()
        judge(0, 409, err("orb_owned"))
        ck("T2 no offer from the site: no ask, even with this server's record", c.op("Q %s 0" % hx(ORIGIN)) == "ASK 0 2")
        fresh()
        judge(0, 409, own)
        ck("T2 no stored record: no ask", c.op("Q - 0") == "ASK 0 2")
        ck("T2 a record for another server: no ask (its token is never sent there)", c.op("Q %s 0" % hx("https://other.example")) == "ASK 0 2")
        ck("T2 a setup boot: no ask (no menu runs to paint the card)", c.op("Q %s 1" % hx(ORIGIN)) == "ASK 0 2")
        ck("T2 the record for this server, a normal boot: ASKING", c.op("Q %s 0" % hx(ORIGIN)) == "ASK 1 3")
        ck("T3 while ASKING the same CLAIM line is ACKed", c.op("L 5 1 0 %s" % ok_line).startswith("CLAIM-ACK|3|"))
        ck("T3 while ASKING another code is busy", c.op("L 5 1 0 %s %s" % (CODE2, hx(ORIGIN))).startswith("CLAIM-NAK busy|3|"))
        ck("T3 ASKING holds the setup reboot", c.op("K") == "BUSY 1")
        ck("T3 ASKING is not dropped as a held code", c.op("E %d" % (ORB_HELD + 1)).startswith("EXPIRE 0 3"))
        ck("T4 a no (turned, timed out, busy) does not go on", c.op("Y 0 7") == "ANSWERED 0 3 0 0")
        ck("T4 a press goes on as the takeover with its own clock", c.op("Y 1 70000000") == "ANSWERED 1 2 1 70000000")
        ck("T4 a second press changes nothing", c.op("Y 1 80000000") == "ANSWERED 0 2 1 70000000")
        ck("T5 the takeover's 409 is never offered again", judge(0, 409, own, now=70000000) == "FAIL owned|0|1" and c.op("M") == "SM 2 0 1 0")
        ck("T2 no ask during the takeover itself", c.op("Q %s 0" % hx(ORIGIN)) == "ASK 0 2")
        ck("T5 the takeover's 401 (not this orb's token) is owned", judge(0, 401, '{"error":"not_this_orb"}', now=70000000) == "FAIL owned|0|1")
        ck("T5 the takeover's 409 not_owned is owned", judge(0, 409, '{"error":"not_owned"}', now=70000000) == "FAIL owned|0|1")
        ck("T5 the takeover's 409 orb_limit is limit", judge(0, 409, err("orb_limit"), now=70000000) == "FAIL limit|0|1")
        ck("T5 the takeover's 410 claim_used is used", judge(0, 410, err("claim_used"), now=70000000) == "FAIL used|0|1")
        ck("T6 the takeover's 429 waits within its own 90 s", judge(0, 429, "", ra=7, now=70000000 + 61 * 1000000) == "RETRY 7000")
        r = judge(0, 200, OKBODY[:-1] + ',"resetContent":true}', now=70000000 + 70 * 1000000)
        ck("T5 the takeover's 200 is OK with its origin", r == "OK cm3x9k2l40000abcd|%s|%s" % (TOKEN, ORIGIN))
        ck("T7 resetContent:true is read", c.op("M") == "SM 2 0 1 1")
        c.op("F")
        ck("T7 finish forgets the takeover and the reset", c.op("M") == "SM 0 0 0 0")
        ck("T2 IDLE never asks", c.op("Q %s 0" % hx(ORIGIN)) == "ASK 0 0")

        # B12: the handover door's answer (orb-os-net o4 §3.3), judged by the claim's own reader.
        def ho(st, body, over=0):
            return c.op("H %d %d %s" % (st, over, hx(body)))
        ck("H1 a handover's 200 gives the new link, no flags",
           ho(200, OKBODY) == "HOK cm3x9k2l40000abcd|%s|0|0" % TOKEN)
        ck("H1 resetContent and forgetWifi are read",
           ho(200, OKBODY[:-1] + ',"resetContent":true,"forgetWifi":true}') == "HOK cm3x9k2l40000abcd|%s|1|1" % TOKEN)
        ck("H1 false flags are no flags",
           ho(200, OKBODY[:-1] + ',"resetContent":false,"forgetWifi":false}') == "HOK cm3x9k2l40000abcd|%s|0|0" % TOKEN)
        for name, body in [('"true"', OKBODY[:-1] + ',"forgetWifi":"true"}'), ("1", OKBODY[:-1] + ',"forgetWifi":1}'),
                           ("nested", '{"orb":{"id":"cm3x9k2l40000abcd","forgetWifi":true},"token":"%s"}' % TOKEN),
                           ("twice", OKBODY[:-1] + ',"forgetWifi":true,"forgetWifi":true}')]:
            ck("H1 forgetWifi %s is no forget" % name, ho(200, body).endswith("|0"))
        ck("H2 a replayed or spent handover (401 not_linked) is unlinked, nothing kept",
           ho(401, '{"error":"not_linked","message":"x"}') == "HFAIL unlinked|1|0|0")
        ck("H2 a handover after release (401) is unlinked", ho(401, "") == "HFAIL unlinked|1|0|0")
        for st in (403, 404, 409, 429, 500, 503, 302, 0):
            ck("H2 a %d is unlinked" % st, ho(st, OKBODY) == "HFAIL unlinked|1|0|0")
        for name, body in [("not JSON", "token"), ("an array", "[" + OKBODY + "]"), ("trailing bytes", OKBODY + "x"),
                           ("a second token", OKBODY[:-1] + ',"token":"%s"}' % TOKEN),
                           ("a short token", OKBODY.replace(TOKEN, TOKEN[:-1])),
                           ("no orb id", '{"token":"%s"}' % TOKEN), ("no token", '{"orb":{"id":"cm3x9k2l40000abcd"}}'),
                           ("a NUL escape", OKBODY.replace("Kitchen", "Kit\\u0000chen")),
                           ("over 1 KiB", OKBODY[:-1] + ',"pad":"%s"}' % ("x" * 1100))]:
            ck("H3 a 200 with %s is unlinked, its token not kept" % name, ho(200, body) == "HFAIL unlinked|1|0|0")
        ck("H3 a 200 the read cap cut is unlinked", ho(200, OKBODY, over=1) == "HFAIL unlinked|1|0|0")
        ck("H3 a refused answer's flags are not read",
           ho(500, OKBODY[:-1] + ',"resetContent":true,"forgetWifi":true}') == "HFAIL unlinked|1|0|0")
        ck("T4 IDLE never answers", c.op("Y 1 1") == "ANSWERED 0 0 0 0")
        fresh()
        ck("T7 a plain claim's 200 carries resetContent too", judge(0, 200, '{"resetContent":true,' + OKBODY[1:]).startswith("OK ") and c.op("M") == "SM 2 0 0 1")
        fresh()
        judge(0, 200, OKBODY)
        ck("T7 no field, no reset", c.op("M") == "SM 2 0 0 0")
        for name, body in [('"true"', OKBODY[:-1] + ',"resetContent":"true"}'), ("1", OKBODY[:-1] + ',"resetContent":1}'),
                           ("nested", '{"orb":{"id":"cm3x9k2l40000abcd","resetContent":true},"token":"%s"}' % TOKEN),
                           ("twice", OKBODY[:-1] + ',"resetContent":true,"resetContent":true}')]:
            fresh()
            judge(0, 200, body)
            ck("T7 resetContent %s is no reset" % name, c.op("M") == "SM 2 0 0 0")
        c.op("F")
        for name, key, body, want in [
            ("true", "k", '{"k":true}', 1), ("false", "k", '{"k":false}', 0), ("null", "k", '{"k":null}', 0),
            ("absent", "k", '{"j":true}', 0), ("an array", "k", "[true]", 0), ("malformed", "k", '{"k":tru}', 0),
            ("after a skipped object", "k", '{"a":{"k":false,"b":[1,{"k":true}]},"k":true}', 1), ("empty", "k", "", 0),
        ]:
            ck("T8 flag %s" % name, c.op("X %s %s" % (hx(key), hx(body))) == "FLAG %d" % want)

        # ---- A13: the record ----
        r = c.op("W %s cm3x9k2l40000abcd %s" % (ORIGIN, TOKEN))
        m = re.match(r"REC (\d+) ([0-9a-f]+)$", r)
        ck("A13 a link writes one record", bool(m) and int(m.group(1)) == 1 + 1 + len(ORIGIN) + 1 + 17 + 1 + 48)
        rec = m.group(2) if m else "00"
        ck("A13 the record reads back whole", c.op("R " + rec) == "READ 1 %s|cm3x9k2l40000abcd|%s" % (ORIGIN, TOKEN))
        b = bytes.fromhex(rec)
        for name, bad in [
            ("truncated by one byte", b[:-1]), ("one byte longer", b + b"\x00"), ("version 2", b"\x02" + b[1:]),
            ("version 0 (erased-looking)", b"\x00" + b[1:]), ("empty", b""), ("all 0xff", b"\xff" * len(b)),
            ("a length past the end", b[:1] + b"\xfe" + b[2:]),
            ("a NUL in the token", b[:-3] + b"\x00" + b[-2:]),
            ("a flipped token byte to '='", b[:-1] + b"="),
            ("an origin that is not one", b[:1] + bytes([len("ftp://x.y")]) + b"ftp://x.y" + b[2 + len(ORIGIN):]),
        ]:
            ck("A13 a record %s reads as unlinked" % name, c.op("R " + (bad.hex() or "-")) == "READ 0 ||")
        ck("A13 a link with a bad token writes nothing", c.op("W %s abc orbd.short" % ORIGIN) == "REC 0 ")
        ck("A13 a link with a bad origin writes nothing", c.op("W ftp://x.y abc %s" % TOKEN) == "REC 0 ")
    finally:
        c.close()
    return fails


# ---- lints over the glue --------------------------------------------------------------------

def read(*p):
    with open(os.path.join(ROOT, *p)) as f:
        return f.read()


def code_only(src):
    src = re.sub(r"/\*[\s\S]*?\*/", "", src)
    return re.sub(r"//[^\n]*", "", src)


def lint_checks(files):
    """files: {relpath: text}. Returns the failed lint names."""
    fails = []

    def ck(name, ok):
        if not ok:
            fails.append(name)

    glue = code_only(files["main/net/orb_claim.c"])
    net = code_only(files["main/net/orb_net.c"])
    kcfg = files["main/Kconfig"]
    defaults = files["sdkconfig.defaults"]
    menu = code_only(files["main/menu/menu_view.c"])
    cmake = files["main/CMakeLists.txt"]

    # A14: the token never reaches a log or a print, and no LAN door reaches the claim.
    logs = re.findall(r"\b(?:ESP_LOG[EWIDV]|printf|puts|fprintf|snprintf)\s*\(([^;]*)\);", glue)
    ck("A14 no log or print call in orb_claim.c names a token", not any(re.search(r"token", a) for a in logs))
    ck("A14 no log or print call in orb_claim.c names the code buffer",
       not any(re.search(r"\bcode\b|\.code\b", a) for a in logs))
    handlers = re.findall(r"static esp_err_t (h_[a-z0-9_]+)\(httpd_req_t \*req\)\n\{([\s\S]*?)\n\}", net)
    ck("A14 the lint found the LAN handlers", len(handlers) > 20)
    ck("A14 no LAN handler calls into the claim", not any("orb_claim_" in body for _, body in handlers))
    ck("A14 the record is read only by the claim module", "orb.site" not in net and '"orb.site"' in glue)

    # A17: the dev-only http option.
    m = re.search(r"config ORB_CLAIM_ALLOW_HTTP\n([\s\S]*?)(?:\n\s*config |\Z)", kcfg)
    ck("A17 ORB_CLAIM_ALLOW_HTTP is a Kconfig option", bool(m))
    ck("A17 it defaults to n", bool(m) and re.search(r"^\s*default n\s*$", m.group(1), re.M) and
       not re.search(r"^\s*default y", m.group(1), re.M))
    ck("A17 sdkconfig.defaults does not turn it on", "CONFIG_ORB_CLAIM_ALLOW_HTTP=y" not in defaults)
    ck("A17 the glue passes the option, not a literal, as allow_http",
       re.search(r"orb_claim_core_line\([^;]*CLAIM_ALLOW_HTTP[^;]*\);", glue) is not None)

    # The serial door: CLAIM and FLASHING are routed; the guard drops oversize lines.
    ck("door routes CLAIM to the claim module",
       re.search(r'vlen == 5 && !memcmp\(line, "CLAIM", 5\)\)\s*\{\s*orb_claim_serial\(operand\);', net) is not None)
    ck("door routes FLASHING", re.search(r'vlen == 8 && !memcmp\(line, "FLASHING", 8\)\)\s*\{\s*orb_claim_flashing\(', net) is not None)
    reader = re.search(r"static void prov_reader_task\(void \*arg\)\n\{([\s\S]*?)\n\}", net)
    rb = reader.group(1) if reader else ""
    ck("door: the reader feeds every fgets through the guard before posting",
       re.search(r"fgets\(line, sizeof\(line\), stdin\)[\s\S]*?if \(!orb_serial_guard_feed\(&[a-z_]+, line, sizeof\(line\), &[a-z_]+\)\) \{"
                 r"[^}]*continue;\s*\}[\s\S]*?net_post_serial\(line\)", rb) is not None)

    # The window: the first-boot latch, the menu's physical press.
    ck("window: orb_net hands the claim module the first-boot latch, never a recovery boot",
       re.search(r"orb_claim_set_first_boot\(s_setup_boot && !s_prov_recovery_session\)", net) is not None)
    act = re.search(r"static void act_usb\(int row\)\n\{([\s\S]*?)\n\}", menu)
    ab = act.group(1) if act else ""
    ck("window: the menu arms only on a physical press",
       re.search(r"if \(!input_router_press_physical\(\)\) \{[^}]*orb_claim_usb_window\(false\)", ab) is not None and
       ab.find("input_router_press_physical") < ab.find("orb_claim_usb_window(true)"))
    ck("window: leaving the page closes it", re.search(r"static void leave_usb\(void\)[^{]*\{[^}]*orb_claim_usb_window\(false\)", menu) is not None)
    sa = re.search(r"void menu_view_set_armed\(bool armed\)\n\{([\s\S]*?)\n\}", menu)
    ck("window: the menu's disarm closes it",
       sa is not None and re.search(r"if \(!armed\)[^;]*orb_claim_usb_window\(false\)", sa.group(1)) is not None)
    ck("window: the glue keeps the deadline itself",
       re.search(r"s_usb_until_us\s*=\s*open\s*\?\s*now_us\(\)\s*\+\s*ORB_CLAIM_USB_WINDOW_US", glue) is not None and
       re.search(r"now_us\(\)\s*<\s*s_usb_until_us", glue) is not None)

    # A15: the setup boot's reboot waits for a claim.
    ap = re.search(r"static void ap_close\(const char \*why\)\n\{([\s\S]*?)\n\}", net)
    apb = ap.group(1) if ap else ""
    ck("A15 ap_close defers the setup reboot while a claim is held or in flight",
       re.search(r"if \(s_setup_boot\) \{\s*if \(orb_claim_busy\(\)\) \{[^}]*s_setup_reboot_wait = true;[^}]*return;", apb) is not None)
    ck("A15 the claim's end brings the deferred reboot",
       re.search(r"case NET_CMD_CLAIM_DONE:[\s\S]*?if \(s_setup_reboot_wait\)[\s\S]*?setup_reboot\(", net) is not None)

    # A13: one record, one commit, on the radio task.
    st = re.search(r"void orb_claim_store_on_radio\(void\)\n\{([\s\S]*?)\n\}", glue)
    stb = st.group(1) if st else ""
    ck("A13 the store writes one blob and commits it",
       stb.count("nvs_set_blob(") == 1 and stb.count("nvs_commit(") == 1 and "nvs_set_str" not in stb)
    ck("A13 the store runs on the radio task", re.search(r"case NET_CMD_CLAIM_STORE:\s*orb_claim_store_on_radio\(\);", net) is not None)
    ck("A13 CLAIM-OK is printed only after the commit answered",
       re.search(r"s_store_rc == ESP_OK[\s\S]{0,200}CLAIM-OK", glue) is not None)

    # TLS: the claim's client is the OS's, which attaches the bundle on every client.
    https = code_only(files["main/net/orb_https.c"])
    ck("TLS: orb_https attaches the CA bundle", ".crt_bundle_attach = esp_crt_bundle_attach" in https)
    ck("TLS: the claim never turns certificate checks off",
       "skip_cert_common_name_check" not in glue and "crt_bundle_attach = NULL" not in glue)
    ck("TLS: the claim posts to the site's door", '"/api/orb/v1/claim"' in glue)
    ck("build: both claim files are in the component", '"net/orb_claim_core.c"' in cmake and '"net/orb_claim.c"' in cmake)

    # ---- O4: the takeover's glue (o4-ownership-design §5.2-§5.4) ----
    tk = re.search(r"static const char \*takeover\(const char \*word, int blen, const char \*ua\)\n\{([\s\S]*?)\n\}", glue)
    tb = tk.group(1) if tk else ""
    ck("O4 the glue has its takeover step", bool(tk))
    ck("O4 CLAIM-CONFIRM is printed after the core agreed to ask, before the card",
       re.search(r"if \(!ask\) return word;\s*ESP_LOGI\(TAG, \"CLAIM-CONFIRM\"\);\s*const orb_confirm_t a = orb_confirm_ask\(", tb) is not None)
    ck("O4 the card is K1's physical-knob ask, with the words file's title and body",
       re.search(r"orb_confirm_ask\(ORB_CLAIM_W_TAKEOVER_TITLE, body, ORB_CONFIRM_WAIT_MS\)", tb) is not None and
       # WL: the body is the words file's, the Wi-Fi road's own only while that road runs the claim
       re.search(r"const char \*body = ORB_CLAIM_W_TAKEOVER_BODY;\s*xSemaphoreTake\(s_mu, portMAX_DELAY\);\s*"
                 r"if \(s_link_via &&\s*orb_link_core_card\(s_card, sizeof s_card, ORB_LINK_W_TAKEOVER_BODY,[^;]*\) > 0\)\s*"
                 r"body = s_card;", tb) is not None)
    ck("O4 only a YES goes on, and a no returns before the token is read",
       re.search(r"orb_claim_core_answered\(&s_sm, a == ORB_CONFIRM_YES, now_us\(\)\)", tb) is not None and
       re.search(r"if \(!go\) \{[^}]*return \"not-confirmed\";\s*\}", tb) is not None and
       tb.find('return "not-confirmed"') < tb.find("load_bearer()") < tb.find("call_site(TAKEOVER_PATH"))
    ck("O4 the bearer is wiped right after the takeover call, and when the read failed",
       re.search(r"call_site\(TAKEOVER_PATH, s_bearer, blen, ua\);\s*wipe\(s_bearer, sizeof s_bearer\);", tb) is not None and
       re.search(r"if \(!load_bearer\(\)\) \{\s*wipe\(s_bearer, sizeof s_bearer\);", tb) is not None)
    ck("O4 the bearer goes only as Authorization, only from call_site",
       glue.count('"Authorization"') == 1 and re.search(r'if \(bearer\) orb_https_set_header\(h, "Authorization", bearer\);', glue) is not None and
       glue.count("call_site(TAKEOVER_PATH") == 1 and glue.count("call_site(CLAIM_PATH, NULL") == 1)
    ck("O4 no log or print call names the bearer", not any(re.search(r"bearer", a, re.I) for a in logs))
    ld = re.search(r"void orb_claim_load_on_radio\(void\)\n\{([\s\S]*?)\n\}", glue)
    lb = ld.group(1) if ld else ""
    ck("O4 the token is read only for the origin being called",
       re.search(r"orb_claim_rec_read\(rec, n, &l\) &&\s*strcmp\(l\.origin, s_origin\) == 0", lb) is not None and
       re.search(r"if \(ok\) \{[^}]*memcpy\(s_bearer \+ 7, l\.token", lb) is not None and "wipe(&l, sizeof l)" in lb)
    ck("O4 the read runs on the radio task", re.search(r"case NET_CMD_CLAIM_LOAD:\s*orb_claim_load_on_radio\(\);", net) is not None
       and ".post_load = claim_post_load" in net)
    ck("O4 the takeover posts to its own door", '#define TAKEOVER_PATH       "/api/orb/v1/takeover"' in files["main/net/orb_claim.c"])
    rc = re.search(r"static void run_call\(void\)\n\{([\s\S]*?)\n\}", glue)
    rb2 = rc.group(1) if rc else ""
    ck("O4 the takeover is tried only after the claim said owned",
       re.search(r'if \(word && !strcmp\(word, "owned"\)\) word = takeover\(word, blen, ua\);', rb2) is not None)
    ck("O4 the reset is taken only from a committed record, and posted after the result line",
       re.search(r'ESP_LOGI\(TAG, "CLAIM-OK %s", s_link->id\);\s*reset = s_sm\.reset;', rb2) is not None and
       re.search(r"finish\(word\);\s*if \(reset\) orb_claim_reset_content\(\);", rb2) is not None and
       re.search(r"void orb_claim_reset_content\(void\)\s*\{\s*s_reset_tries = 0;\s*post_reset\(\);\s*\}", glue) is not None)
    ck("O4 the setup boot is latched for the claim", "orb_claim_set_setup_boot(s_setup_boot);" in net)
    ck("O4 the ask is given the stored record's origin and the setup boot",
       "orb_claim_core_ask(&s_sm, s_linked_origin, s_setup_boot)" in glue)
    words = files["main/net/orb_claim_words.h"]
    t = re.search(r'#define ORB_CLAIM_W_TAKEOVER_TITLE "([^"]*)"', words)
    # the macro's own string pieces only (its continuation lines), not the words that follow it
    bm = re.search(r"#define ORB_CLAIM_W_TAKEOVER_BODY[ \t]*\\?\s*((?:\"[^\"]*\"[ \t]*\\?\s*)+)", words)
    b = re.findall(r'"([^"]*)"', bm.group(1)) if bm else []
    body = "".join(b)
    ck("O4 the card's words fit K1's card (title <= 15, body <= 160, printable ASCII)",
       bool(t) and 0 < len(t.group(1)) <= 15 and 0 < len(body) <= 160 and all(32 <= ord(ch) < 127 for ch in t.group(1) + body))
    theme = code_only(files["main/art/orb_theme.c"])
    ra = re.search(r"static void reset_all_job\(void \*arg\)\n\{([\s\S]*?)\n\}", theme)
    rab = ra.group(1) if ra else ""
    ck("O4 the reset deletes each file without posting a clear, then clears each app inline",
       "orb_theme_delete(ent[i].id, NULL, NULL)" in rab and "clear_job(&r);" in rab and "orb_jobs_post" not in rab)
    ck("O4 the reset is one job", re.search(r"esp_err_t orb_theme_post_reset_all\(void\)\s*\{\s*return orb_jobs_post\(reset_all_job, NULL, 0\);", theme) is not None)
    # B15: the same job empties the three places and the home location, after the themes.
    pi = rab.find("orb_places_clear(i)")
    ck("B15 the reset clears every place slot", re.search(r"for \(int i = 0; i < ORB_PLACES_N; i\+\+\)", rab) is not None and pi > 0)
    ck("B15 the reset clears the home location", "orb_home_clear()" in rab)
    ck("B15 places and home go after the themes and the apps, in the same job",
       0 < rab.find("clear_job(&r);") < pi < rab.find("orb_home_clear()"))
    ck("B15 the takeover card says places and home go too", "its themes, places and home are removed" in body)
    # BF22 (§22): the same line counted theme choices cleared and read like an uninstall.
    ck("BF22 the reset's log says the apps are back on their plain face, not let go",
       "%d app(s) back on their plain face" in rab and "app(s) let go" not in rab)
    # B12: the handover's caller (orb_studio.c) keeps its new link through the claim module only.
    ck("B12 the relink is one blob, one commit", re.search(
        r"esp_err_t orb_claim_relink_on_radio\(const orb_claim_link_t \*link\)\n\{[\s\S]*?nvs_set_blob\(h, CLAIM_NVS_KEY, rec, n\);\s*if \(e == ESP_OK\) e = nvs_commit\(h\);[\s\S]*?s_cur = \*link;", glue) is not None)
    ck("B12 the RAM copy changes only after the commit", re.search(
        r"wipe\(rec, sizeof rec\);\s*if \(e == ESP_OK\) \{\s*if \(s_mu\) xSemaphoreTake\(s_mu, portMAX_DELAY\);\s*s_cur = \*link;", glue) is not None)

    # SM: the site move's record rules (docs/specs/sm-site-move-firmware.md §3).
    def body(sig):
        m = re.search(re.escape(sig) + r"[^{;]*\{([\s\S]*?)\n\}", glue)
        return m.group(1) if m else ""
    move = body("static void move_run(void)")
    mend = body("static void move_end(const char *from, const char *word, const char *ua)")
    ck("SM the move's road runs and answers its own walk",
       move != "" and "MOVE_CODE_PATH" in move and "LINK_POLL_PATH" in move)
    ck("SM the road claims through the cable's machine, record and all",
       re.search(r"orb_claim_core_take\(&s_sm, s_lk\.code, to, false, now_us\(\)\)[\s\S]*run_call\(\);", move) is not None)
    ck("SM A's RAM token flows nowhere but the two reports' bearer",
       not re.search(r"nvs_set_blob\([^)]*s_bearer|\.token[^;]*s_bearer|s_cur[^;]*s_bearer", glue))
    ck("SM a move keeps its token only from the stored record, before any call",
       re.search(r"if \(!load_bearer\(\)\) \{ link_end", move) is not None and
       -1 < move.find("if (!load_bearer())") < move.find("LINK_START_PATH"))
    ck("SM a move that went leaves the origin at the new site (the record's)",
       re.search(r"if \(word\) \{[\s\S]{0,140}snprintf\(s_origin, sizeof s_origin, \"%s\", from\)", mend) is not None)
    ck("SM the report's answer is unread (best-effort, once)",
       mend.count("attempt(") == 1 and re.search(r"attempt\(\"move done\"[\s\S]*?&ra\);", mend) is not None and
       "status ==" not in mend and "move_reported" not in mend)
    ck("SM the report to A follows the record: run_call, then move_end",
       -1 < move.find("run_call();") < move.rfind("move_end(from, word, ua)"))
    ck("SM a 401 unlink wipes the RAM bearer with the record it erases",
       re.search(r"s_linked_origin\[0\] = '\\0';\s*wipe\(s_bearer", glue) is not None)
    ck("SM the move's claim bar is the flag, set only around the claim",
       re.search(r"s_link_via = true;\s*s_move_via = true;\s*run_call\(\);\s*s_move_via = false;\s*s_link_via = false;", move) is not None)
    # R5: the page's words belong to the words file, and the glue calls the core for them.
    # Comments are not code: the rule is about what the C says, not what a note beside it quotes.
    sm_c = ["main/net/orb_claim.c", "main/net/orb_link_core.c", "main/net/orb_studio.c",
            "main/net/orb_studio_core.c", "main/menu/menu_view.c"]
    ck("SM the move's header word lives in the words file alone (R5)",
       re.search(r'#define ORB_LINK_W_MOVE_TO +"Moving to %s"', words) is not None and
       not any("Moving to" in code_only(read(s)) for s in sm_c) and
       "orb_link_core_move_header(&s_lk, ORB_LINK_W_MOVE_TO" in glue)
    return fails


SOURCES = ["main/net/orb_claim.c", "main/net/orb_net.c", "main/Kconfig", "sdkconfig.defaults",
           "main/menu/menu_view.c", "main/CMakeLists.txt", "main/net/orb_https.c",
           "main/net/orb_claim_words.h", "main/art/orb_theme.c"]

# (name, file, old, new): each must turn the suite red.
MUTANTS = [
    ("the guard dispatches a full buffer", CORE,
     "    if (!ends && cap > 1 && n >= cap - 1) {", "    if (false) {"),
    ("the guard forgets the tail", CORE, "        if (ends) g->dropping = false;\n        return false;",
     "        g->dropping = false;\n        return false;"),
    ("the window is checked after the fields", CORE,
     '    if (!window_open) return "CLAIM-NAK not-in-setup";\n', ""),
    ("http accepted in a release build", CORE, '    else if (allow_http && !strncmp(o, "http://", 7)) h = o + 7;',
     '    else if (!strncmp(o, "http://", 7)) h = o + 7;'),
    ("a path accepted", CORE, "           c == '-' || c == '.';\n}", "           c == '-' || c == '.' || c == '/';\n}"),
    ("an origin of 64 bytes", CORE, "len > ORB_CLAIM_ORIGIN_MAX", "len > ORB_CLAIM_ORIGIN_MAX + 1"),
    ("uppercase code accepted", CORE, "(s[i] >= 'a' && s[i] <= 'f')", "(s[i] >= 'a' && s[i] <= 'f') || (s[i] >= 'A' && s[i] <= 'F')"),
    ("a different code while CALLING replaces it", CORE,
     '    if (sm->state == ORB_CLAIM_CALLING || sm->state == ORB_CLAIM_ASKING) return "CLAIM-NAK busy";\n', ""),
    ("the re-push is refused", CORE, '    if (same) return "CLAIM-ACK";', '    if (same && sm->state == ORB_CLAIM_IDLE) return "CLAIM-ACK";'),
    ("a held code never expires", CORE, "now_us - sm->held_us < ORB_CLAIM_HELD_US) return false;",
     "true) return false;"),
    ("finish keeps the code", CORE, "    wipe(sm->code, sizeof sm->code);\n", ""),
    ("a second token: the last one wins", CORE, "if (got_tok || r != ORB_JSON_STR", "if (r != ORB_JSON_STR"),
    ("trailing bytes accepted", CORE, "return got_tok && got_id && tail_clean(&j);", "return got_tok && got_id;"),
    ("the token grammar loosened", CORE, "strlen(t) != ORB_CLAIM_TOKEN_LEN ||", ""),
    ("the id alphabet loosened", CORE,
     "    for (size_t i = 0; i < n; i++) {\n        const char c = s[i];", "    for (size_t i = 0; i < 0; i++) {\n        const char c = s[i];"),
    ("the NUL escape let through", CORE, "    if (has_nul_escape(body, len)) return false;\n", ""),
    ("an oversize body read", CORE, "if (over || !body", "if (!body"),
    ("a refused body's token kept", CORE,
     "            memset(link, 0, sizeof *link);     /* a token in a refused body is not kept */\n", ""),
    ("409 limit read as owned", CORE, 'return strcmp(w, "orb_limit") ? "owned" : "limit";', 'return "owned";'),
    ("410 used read as expired", CORE, 'return strcmp(w, "claim_used") ? "expired" : "used";', 'return "expired";'),
    ("a lost request re-sent", CORE, '    default:                return "no-internet";   /* LOST: never re-sent (§4.3) */',
     '    default: *retry_ms = 1; return NULL;'),
    ("TLS failures retried", CORE, '    case ORB_CLAIM_T_TLS:   return "tls";', '    case ORB_CLAIM_T_TLS:   *retry_ms = 1; return NULL;'),
    ("Retry-After uncapped", CORE, "        if (s > ORB_CLAIM_BUSY_CAP_S) s = ORB_CLAIM_BUSY_CAP_S;\n", ""),
    ("429 retried forever", CORE, "sm->busy_retries < ORB_CLAIM_BUSY_RETRIES", "true"),
    ("the record reads a short blob", CORE, "take(b, n, &at, l->token, sizeof l->token) && at == n &&",
     "take(b, n, &at, l->token, sizeof l->token) &&"),
    ("the record ignores its version", CORE, "b && n >= 1 && b[0] == 1 &&", "b && n >= 1 &&"),
    # glue lints
    ("the token logged", "main/net/orb_claim.c", 'ESP_LOGI(TAG, "CLAIM-OK %s", s_link->id);',
     'ESP_LOGI(TAG, "CLAIM-OK %s %s", s_link->id, s_link->token);'),
    ("http on by default", "main/Kconfig", "        depends on ORB_NET_ENABLE\n        default n\n        help\n            docs/specs/o1-claim-design.md",
     "        depends on ORB_NET_ENABLE\n        default y\n        help\n            docs/specs/o1-claim-design.md"),
    ("the reader skips the guard", "main/net/orb_net.c", "if (!orb_serial_guard_feed(&guard, line, sizeof(line), &warn)) {",
     "if (false && !orb_serial_guard_feed(&guard, line, sizeof(line), &warn)) {"),
    ("a recovery boot opens the window", "main/net/orb_net.c", "orb_claim_set_first_boot(s_setup_boot && !s_prov_recovery_session)",
     "orb_claim_set_first_boot(s_setup_boot)"),
    ("an injected press arms", "main/menu/menu_view.c", "    if (!input_router_press_physical()) {          /* O1: a hand, never an injection */",
     "    if (false) {          /* O1: a hand, never an injection */"),
    ("the setup reboot ignores the claim", "main/net/orb_net.c", "        if (orb_claim_busy()) {", "        if (false) {"),
    ("CLAIM-OK before the commit", "main/net/orb_claim.c", "if (got && s_store_rc == ESP_OK) {", "if (got) {"),
    # O4: the takeover
    ("the ask ignores the record's origin", CORE, "    if (!linked_origin || !linked_origin[0] || strcmp(linked_origin, sm->origin) != 0) return false;\n", ""),
    ("the ask in a setup boot", CORE, "sm->takeover || setup_boot) return false;", "sm->takeover) return false;"),
    ("the ask without the site's offer", CORE, "if (sm->state != ORB_CLAIM_CALLING || !sm->offered ||", "if (sm->state != ORB_CLAIM_CALLING ||"),
    ("a no goes on", CORE, "if (sm->state != ORB_CLAIM_ASKING || !yes) return false;", "if (sm->state != ORB_CLAIM_ASKING) return false;"),
    ("the takeover keeps the claim's clock", CORE, "    sm->call_us = now_us;                      /* the takeover call's own 90 s */\n", ""),
    ("ASKING takes a new code", CORE, "if (sm->state == ORB_CLAIM_CALLING || sm->state == ORB_CLAIM_ASKING) return \"CLAIM-NAK busy\";",
     "if (sm->state == ORB_CLAIM_CALLING) return \"CLAIM-NAK busy\";"),
    ("the takeover's 401 read as server", CORE, '    if (sm->takeover && status == 401) return "owned";\n', ""),
    ("an offer during the takeover", CORE, "if (status == 409 && !sm->takeover && !strcmp(w, \"owned\") && !over)", "if (status == 409 && !strcmp(w, \"owned\") && !over)"),
    ("the flag takes any value", CORE, "            found = r == ORB_JSON_TRUE;", "            found = true;"),
    ("the flag takes the last of two", CORE, "            if (found) return false;            /* twice: refused, never \"the last one wins\" */\n", ""),
    ("the reset never read", CORE, '        sm->reset = orb_claim_core_flag(body, len, "resetContent");   /* O4 §5.3 */\n', ""),
    ("finish keeps the takeover", CORE, "    sm->offered = sm->takeover = sm->reset = false;\n", ""),
    ("the takeover call without the press", "main/net/orb_claim.c", "    if (!go) {", "    if (false) {"),
    ("the bearer logged", "main/net/orb_claim.c", 'ESP_LOGW(TAG, "takeover: the link record could not be read");',
     'ESP_LOGW(TAG, "takeover: the link record could not be read %s", s_bearer);'),
    ("the token read for any origin", "main/net/orb_claim.c", " &&\n             strcmp(l.origin, s_origin) == 0;", ";"),
    ("the reset before the record", "main/net/orb_claim.c", "            reset = s_sm.reset;\n", ""),
    ("the setup boot never latched", "main/net/orb_net.c", "        orb_claim_set_setup_boot(s_setup_boot);   /* O4: no takeover card without a menu */\n", ""),
    ("the bearer kept after the call", "main/net/orb_claim.c", "    const char *w = call_site(TAKEOVER_PATH, s_bearer, blen, ua);\n    wipe(s_bearer, sizeof s_bearer);",
     "    const char *w = call_site(TAKEOVER_PATH, s_bearer, blen, ua);"),
    ("the reset posts a clear per file", "main/art/orb_theme.c", "orb_theme_delete(ent[i].id, NULL, NULL)", "orb_theme_delete(ent[i].id, NULL, &(bool){false})"),
    # B12 / B15
    ("a handover of any status taken", CORE, "    if (status != 200 || orb_claim_core_answer(200, body, len, over, link) != NULL) {",
     "    if (orb_claim_core_answer(200, body, len, over, link) != NULL) {"),
    ("a handover's refused body kept", CORE, "        memset(link, 0, sizeof *link);\n        return \"unlinked\";", "        return \"unlinked\";"),
    ("forgetWifi any value", CORE, '    *forget = orb_claim_core_flag(body, len, "forgetWifi");', '    *forget = true;'),
    ("resetContent never read on a handover", CORE, '    *reset = orb_claim_core_flag(body, len, "resetContent");', '    *reset = false;'),
    ("the reset leaves the places", "main/art/orb_theme.c", "        if (orb_places_clear(i) == NULL) places++;", "        places++;"),
    ("the reset leaves home", "main/art/orb_theme.c", "had_home && orb_home_clear() == NULL", "had_home"),
    ("the reset says the apps were let go", "main/art/orb_theme.c", "%d app(s) back on their plain face", "%d app(s) let go"),
    ("the relink before the commit", "main/net/orb_claim.c", "    wipe(rec, sizeof rec);\n    if (e == ESP_OK) {\n        if (s_mu) xSemaphoreTake(s_mu, portMAX_DELAY);\n        s_cur = *link; ",
     "    wipe(rec, sizeof rec);\n    {\n        if (s_mu) xSemaphoreTake(s_mu, portMAX_DELAY);\n        s_cur = *link; "),
    # SM: the site move's record rules (docs/specs/sm-site-move-firmware.md)
    ("SM the gone move rewinds the origin anyway", "main/net/orb_claim.c",
     "    if (word) {\n        xSemaphoreTake(s_mu, portMAX_DELAY);\n        snprintf(s_origin, sizeof s_origin, \"%s\", from);   /* home: the next call's default */\n        xSemaphoreGive(s_mu);\n    }\n",
     "    xSemaphoreTake(s_mu, portMAX_DELAY);\n    snprintf(s_origin, sizeof s_origin, \"%s\", from);\n    xSemaphoreGive(s_mu);\n"),
    ("SM the road runs without A's token", "main/net/orb_claim.c",
     "    if (!load_bearer()) { link_end(\"orb-error\"); return; }\n", ""),
    ("SM the move's bar is left up after the claim", "main/net/orb_claim.c",
     "    s_move_via = false;\n    s_link_via = false;", "    s_link_via = false;"),
    ("SM A's token stored in the record", "main/net/orb_claim.c",
     "    wipe(s_bearer, sizeof s_bearer);                   /* A's token: kept only until this report */",
     "    memcpy(s_cur.token, s_bearer + 7, ORB_CLAIM_TOKEN_LEN);\n    wipe(s_bearer, sizeof s_bearer);"),
    ("SM an unlink leaves the RAM bearer behind", "main/net/orb_claim.c",
     "    wipe(s_bearer, sizeof s_bearer);   /* SM: the record is gone, so its RAM bearer is gone too */\n", ""),
    ("SM the report's answer is read", "main/net/orb_claim.c",
     "attempt(\"move done\", from, MOVE_DONE_PATH, s_link_body, n, s_bearer, ua, &tr, &status, &ra);",
     "attempt(\"move done\", from, MOVE_DONE_PATH, s_link_body, n, s_bearer, ua, &tr, &status, &ra);\n        if (status == 404) { wipe(s_bearer, sizeof s_bearer); return; }"),
]


def run_suite(exe, files):
    return core_checks(exe) + lint_checks(files)


def main():
    files = {p: read(*p.split("/")) for p in SOURCES}
    try:
        exe = build()
    except RuntimeError as e:
        print(e)
        return 1
    fails = run_suite(exe, files)
    for f in fails:
        print("FAIL", f)
    if fails:
        print("host_claim_test: %d FAILED" % len(fails))
        return 1
    print("host_claim_test: all checks pass")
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
            if rel == os.path.relpath(CORE, ROOT):
                try:
                    mexe = build(core_src=mutated, strict=False)
                except RuntimeError:
                    print("mutant killed (no compile): %s" % name)
                    continue
                try:
                    mf = core_checks(mexe) + lint_checks(files)
                except RuntimeError:
                    # A mutant that trips a sanitizer or kills the harness is killed by the
                    # suite itself: it cannot answer the checks at all.
                    print("mutant killed (harness aborted): %s" % name)
                    continue
            else:
                f2 = dict(files)
                f2[rel] = mutated
                mf = core_checks(exe) + lint_checks(f2)
            if mf:
                print("mutant killed: %s (%d checks)" % (name, len(mf)))
            else:
                print("MUTANT SURVIVED: %s" % name)
                survived.append(name)
        if survived:
            print("host_claim_test: %d mutants survived" % len(survived))
            return 1
        print("host_claim_test: all %d mutants killed" % len(MUTANTS))
    return 0


if __name__ == "__main__":
    sys.exit(main())
