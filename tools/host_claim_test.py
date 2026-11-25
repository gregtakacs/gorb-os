#!/usr/bin/env python3
"""host_claim_test.py — the cable claim (docs/specs/o1-claim-design.md), on host gcc.

main/net/orb_claim_core.c is every decision the claim makes: the serial door's line guard,
the CLAIM verb (no window since BF §3: a linked orb asks on the glass first, a turned card
keeps the glass quiet for 30 s), the origin's grammar, the RAM-only state machine, the claim
call's body, the judgement of each answer (retries included) and the one NVS record. It is
pure C with the clock passed in, so it is compiled VERBATIM here beside main/app/orb_json.c
(the tokenizer it reads answers with) and a harness that drives every hostile case of the
spec's §11 table — no radio, no site.

The lints then pin what a host build cannot see: the glue (orb_claim.c) never names the
token in a log or print call; no LAN handler reaches the claim; the dev-only http option is
off by default and absent from sdkconfig.defaults; the serial door routes CLAIM and FLASHING
and drops oversize lines through the guard; not-in-setup is never printed and the SET UP OVER USB
page is gone; the confirm card goes up before any call (the setup screen paints it in a setup
boot, from the knob driver alone); a setup boot's reboot waits for a claim in flight. --mutations proves the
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
        } else if (op == 'L') {                           /* L <now> <http> <operand> */
            long long now; int http, off = 0;
            if (sscanf(a, "%lld %d%n", &now, &http, &off) < 2) { puts("BAD"); continue; }
            const char *opnd = a + off + (a[off] == ' ');   /* exactly one separator: the rest is the operand */
            const char *r = orb_claim_core_line(&sm, opnd, http, now);
            printf("%s|%d|%s|%s\n", r, sm.state, sm.code, sm.origin);
        } else if (op == 'N') {                           /* N <now>: a NULL operand */
            long long now = 0;
            sscanf(a, "%lld", &now);
            printf("%s|%d\n", orb_claim_core_line(&sm, NULL, 0, now), sm.state);
        } else if (op == 'S') {                           /* S <now> <leased> [<linked>] */
            long long now; int leased, linked = 0; sscanf(a, "%lld %d %d", &now, &leased, &linked);
            const bool r = orb_claim_core_start(&sm, leased, linked, now);
            printf("START %d %d\n", r, sm.state);
        } else if (op == 'C') {                           /* C <linked>: BF §3, ask before the call? */
            int linked = 0; sscanf(a, "%d", &linked);
            const bool r = orb_claim_core_confirm(&sm, linked);
            printf("CONFIRM %d %d\n", r, sm.state);
        } else if (op == 'Z') {                           /* Z <yes> <turned> <now>: the card's answer */
            int yes, turned; long long now;
            if (sscanf(a, "%d %d %lld", &yes, &turned, &now) != 3) { puts("BAD"); continue; }
            const bool r = orb_claim_core_confirmed(&sm, yes, turned, now);
            printf("CONFIRMED %d %d %d %d\n", r, sm.state, sm.pressed, sm.declined);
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
        } else if (op == 'Q') {                           /* Q <hex linked origin | -> <now> (O4, BF §3) */
            char hx[512]; long long now = 0;
            if (sscanf(a, "%511s %lld", hx, &now) != 2) { puts("BAD"); continue; }
            int n = unhexb(hx, buf, sizeof buf - 1); if (n < 0) { puts("BAD"); continue; }
            buf[n] = 0;
            const int r = orb_claim_core_ask(&sm, n ? (const char *)buf : NULL, now);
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
        } else if (op == 'c') {                           /* c <move>: BF §12, did this link change the owner? */
            int move = 0; sscanf(a, "%d", &move);
            printf("CHANGED %d %d\n", orb_claim_core_owner_changed(&sm, move), sm.same);
        } else if (op == 'n') {                           /* n <epoch>: the next epoch */
            unsigned long e = 0; sscanf(a, "%lu", &e);
            printf("NEXT %lu\n", (unsigned long)orb_owner_next((uint32_t)e));
        } else if (op == 'U') {                           /* U <epoch> <owed>: the owner record */
            unsigned long e = 0; unsigned o = 0; sscanf(a, "%lu %u", &e, &o);
            unsigned char rec[16];
            const size_t n = orb_owner_rec_write((uint32_t)e, (uint8_t)o, rec, sizeof rec);
            printf("OREC %zu ", n);
            for (size_t i = 0; i < n; i++) printf("%02x", rec[i]);
            puts("");
        } else if (op == 'V') {                           /* V <hex record> */
            char hx[256]; if (sscanf(a, "%255s", hx) != 1) { puts("BAD"); continue; }
            int n = unhexb(hx, buf, sizeof buf); if (n < 0) { puts("BAD"); continue; }
            uint32_t e = 77; uint8_t o = 77;
            const bool ok = orb_owner_rec_read(buf, (size_t)n, &e, &o);
            printf("OREAD %d %lu %u\n", ok, (unsigned long)e, (unsigned)o);
        } else if (op == 'T') {                           /* T <http> <operand>: BF §14, the HOME verb */
            int http = 0, off = 0;
            if (sscanf(a, "%d%n", &http, &off) < 1) { puts("BAD"); continue; }
            const char *opnd = a + off + (a[off] == ' ');
            char o[ORB_CLAIM_ORIGIN_MAX + 1];
            memset(o, 'x', sizeof o);
            const char *r = orb_claim_core_home_line(opnd, http, o, sizeof o);
            printf("HOME %s|%s\n", r ? r : "OK", o);
        } else if (op == 'D') {                           /* D <http> <hex linked|-> <hex home|-> <hex default|-> */
            int http = 0; char h1[200], h2[200], h3[200];
            if (sscanf(a, "%d %199s %199s %199s", &http, h1, h2, h3) != 4) { puts("BAD"); continue; }
            static char l1[100], l2[100], l3[100];
            int n1 = unhexb(h1, (unsigned char *)l1, 99), n2 = unhexb(h2, (unsigned char *)l2, 99), n3 = unhexb(h3, (unsigned char *)l3, 99);
            if (n1 < 0 || n2 < 0 || n3 < 0) { puts("BAD"); continue; }
            l1[n1] = l2[n2] = l3[n3] = 0;
            const char *r = orb_claim_core_link_origin(l1, l2, l3, http);
            printf("LO %s\n", r ? r : "-");
        } else if (op == 'I') {                           /* I <word|-> <setup> <sta> <creds> <restarted>: BF §15 */
            char w[40]; int su, st, cr, rs;
            if (sscanf(a, "%39s %d %d %d %d", w, &su, &st, &cr, &rs) != 5) { puts("BAD"); continue; }
            printf("RESTART %d\n", orb_claim_core_setup_restart(strcmp(w, "-") ? w : NULL, su, st, cr, rs));
        } else if (op == 'P') {                           /* P: BF §3, the press and the quiet time */
            printf("PRESS %d %d %lld %lld\n", sm.pressed, sm.declined, (long long)sm.declined_us, (long long)sm.call_us);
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

        # ---- A4 / BF §3: there is no window ----
        ok_line = "%s %s" % (CODE, hx(ORIGIN))
        ck("A2 a NULL operand is bad-code", c.op("N 0") == "CLAIM-NAK bad-code|0")
        ck("H3.10 garbage is bad-code, never not-in-setup", c.op("L 0 0 zz").startswith("CLAIM-NAK bad-code|0"))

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
            r = c.op("L 0 0 %s" % operand)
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
        r = c.op("L 0 1 %s %s" % (CODE, hx("http://dev.local:3000")))
        ck("A3 the dev option lets http through the verb", r.startswith("CLAIM-ACK|1|"))
        c.op("F")

        # ---- A5: the state machine ----
        r = c.op("L 1000 0 %s %s" % (CODE, hx("https://Test.TheOrb.Studio")))
        ck("A5 IDLE takes a valid line: ACK, HELD, origin stored lowercase",
           r == "CLAIM-ACK|1|%s|https://test.theorb.studio" % CODE)
        ck("A5 HELD is busy", c.op("K") == "BUSY 1")
        ck("A5 the same line again while HELD: ACK", c.op("L 2000 0 %s %s" % (CODE, hx(ORIGIN))).startswith("CLAIM-ACK|1|" + CODE))
        ck("A5 no lease: no call", c.op("S 3000 0") == "START 0 1")
        r = c.op("L 4000 0 %s %s" % (CODE2, hx(ORIGIN)))
        ck("A5 a different code while HELD replaces it", r.startswith("CLAIM-ACK|1|" + CODE2))
        ck("A5 the lease starts the call", c.op("S 5000 1") == "START 1 2")
        ck("A5 the same line while CALLING: ACK, still CALLING",
           c.op("L 6000 0 %s %s" % (CODE2, hx(ORIGIN))).startswith("CLAIM-ACK|2|" + CODE2))
        ck("A5 a different code while CALLING: busy, the held one kept",
           c.op("L 7000 0 %s %s" % (CODE, hx(ORIGIN))).startswith("CLAIM-NAK busy|2|" + CODE2))
        ck("A5 the same code at another origin while CALLING: busy",
           c.op("L 7000 0 %s %s" % (CODE2, hx("https://other.example"))).startswith("CLAIM-NAK busy|2|"))
        ck("A5 a CALLING claim does not expire", c.op("E %d" % (5000 + 11 * MIN)).startswith("EXPIRE 0 2"))
        ck("A5 finish: IDLE, code and origin wiped", c.op("F") == "FINISH 0 1 1")
        ck("A5 IDLE is not busy", c.op("K") == "BUSY 0")

        # ---- A6: a held code's ten minutes ----
        c.op("L 0 0 %s" % ok_line)
        ck("A6 at 9:59 the code is still held", c.op("E %d" % (10 * MIN - 1000000)) == "EXPIRE 0 1 0")
        ck("A6 at 10:00 it is dropped and wiped", c.op("E %d" % (10 * MIN)) == "EXPIRE 1 0 1")
        c.op("L 0 0 %s" % ok_line)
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
        c.op("L 0 0 %s" % ok_line)
        c.op("S 0 1")
        ck("A8 a TLS failure is tls, never retried", judge(2, 0) == "FAIL tls|0|1")
        c.op("F"); c.op("L 0 0 %s" % ok_line); c.op("S 0 1")
        ck("A12 a connect that sent nothing is retried once after 3 s", judge(1, 0) == "RETRY 3000")
        ck("A12 the second connect failure is no-internet", judge(1, 0, now=3000000) == "FAIL no-internet|0|1")
        c.op("F"); c.op("L 0 0 %s" % ok_line); c.op("S 0 1")
        ck("A12 a request sent with no answer is never re-sent", judge(3, 0) == "FAIL no-internet|0|1")
        c.op("F"); c.op("L 0 0 %s" % ok_line); c.op("S 0 1")
        ck("A12 no memory is orb-error", judge(4, 0) == "FAIL orb-error|0|1")
        c.op("F"); c.op("L 0 0 %s" % ok_line); c.op("S 0 1")
        ck("A12 429 with Retry-After 7 waits 7 s", judge(0, 429, err("throttled"), ra=7) == "RETRY 7000")
        ck("A12 429 with no Retry-After waits 5 s", judge(0, 429, err("throttled"), now=7000000) == "RETRY 5000")
        ck("A12 a third 429 gives up as busy", judge(0, 429, err("throttled"), ra=1, now=12000000) == "FAIL busy|0|1")
        c.op("F"); c.op("L 0 0 %s" % ok_line); c.op("S 0 1")
        ck("A12 a Retry-After of an hour is capped at 30 s", judge(0, 429, "", ra=3600) == "RETRY 30000")
        c.op("F"); c.op("L 0 0 %s" % ok_line); c.op("S 0 1")
        ck("A12 a 429 whose wait would pass the 90 s deadline gives up",
           judge(0, 429, "", ra=30, now=61 * 1000000) == "FAIL busy|0|1")
        ck("A12 a connect retry past the deadline gives up", judge(1, 0, now=88 * 1000000) == "FAIL no-internet|0|1")
        c.op("F"); c.op("L 0 0 %s %s" % (CODE, hx("https://Orbs.Example:8443"))); c.op("S 0 1")
        ck("A16 success carries the held origin into the record",
           judge(0, 200, OKBODY) == "OK cm3x9k2l40000abcd|%s|https://orbs.example:8443" % TOKEN)
        c.op("F")
        c.op("L 0 0 %s" % ok_line); c.op("S 0 1")
        ck("A7 a replayed code (410 claim_used) -> used", judge(0, 410, err("claim_used")) == "FAIL used|0|1")
        c.op("F")

        # ---- O4: the takeover (o4-ownership-design §5.1) ----
        def fresh(now=0):
            c.op("F"); c.op("L %d 0 %s" % (now, ok_line)); c.op("S %d 1" % now)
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
        ck("T2 the record for this server, a normal boot: ASKING", c.op("Q %s 0" % hx(ORIGIN)) == "ASK 1 3")
        ck("T3 while ASKING the same CLAIM line is ACKed", c.op("L 5 0 %s" % ok_line).startswith("CLAIM-ACK|3|"))
        ck("T3 while ASKING another code is busy", c.op("L 5 0 %s %s" % (CODE2, hx(ORIGIN))).startswith("CLAIM-NAK busy|3|"))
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

        # ---- BF §3: the claim gate (docs/specs/bf-v191-bench-fixes-firmware.md §3.3) ----
        def held(now=0, code=CODE, origin=ORIGIN):
            c.op("F")
            return c.op("L %d 0 %s %s" % (now, code, hx(origin)))
        ck("H3.1 unlinked, any boot: CLAIM-ACK and HELD (the window was the only gate)", held().startswith("CLAIM-ACK|1|"))
        ck("H3.1 unlinked: no card is raised", c.op("C 0") == "CONFIRM 0 1")
        ck("H3.1 unlinked: the lease starts the call at once", c.op("S 0 1 0") == "START 1 2")
        held()
        ck("H3.2 linked: no call before the card, even with a lease", c.op("S 0 1 1") == "START 0 1")
        ck("H3.2 linked: HELD -> CONFIRMING (CLAIM-CONFIRM, the card)", c.op("C 1") == "CONFIRM 1 4")
        ck("H3.2 CONFIRMING never calls", c.op("S 1 1 1") == "START 0 4")
        ck("H3.2 CONFIRMING holds a setup boot's reboot", c.op("K") == "BUSY 1")
        ck("H3.2 CONFIRMING is not raised twice", c.op("C 1") == "CONFIRM 0 4")
        ck("H3.2 CONFIRMING is not dropped as a held code", c.op("E %d" % (ORB_HELD + 1)).startswith("EXPIRE 0 4"))
        ck("H3.5 CONFIRMING, the same line again: ACK (O1's re-push)", c.op("L 5 0 %s" % ok_line).startswith("CLAIM-ACK|4|"))
        ck("H3.5 CONFIRMING, a different code: busy, the held one kept",
           c.op("L 5 0 %s %s" % (CODE2, hx(ORIGIN))).startswith("CLAIM-NAK busy|4|" + CODE))
        ck("H3.5 CONFIRMING, the same code at another origin: busy",
           c.op("L 5 0 %s %s" % (CODE, hx("https://other.example"))).startswith("CLAIM-NAK busy|4|"))
        ck("H3.3 an injected press, a timeout, a busy glass: no yes, no quiet time",
           c.op("Z 0 0 60000000") == "CONFIRMED 0 4 0 0")
        c.op("F")
        ck("H3.3 after the timeout a new code is taken at once (only a turn starts the quiet time)",
           c.op("L 61000000 0 %s" % ok_line).startswith("CLAIM-ACK|1|"))
        c.op("C 1")
        ck("H3.2 a press: back to HELD with the press", c.op("Z 1 0 2000000") == "CONFIRMED 1 1 1 0")
        ck("H3.2 a second answer changes nothing", c.op("Z 1 0 2000001") == "CONFIRMED 0 1 1 0")
        ck("H3.2 the pressed code is not asked again", c.op("C 1") == "CONFIRM 0 1")
        ck("H3.9 pressed, no lease yet: no call (a setup boot waits for its lease)", c.op("S 3000000 0 1") == "START 0 1")
        ck("H3.9 pressed, then the lease: the call", c.op("S 4000000 1 1") == "START 1 2")
        held()
        c.op("C 1"); c.op("Z 1 0 1")
        ck("H3.2 a newer code from the page needs its own press",
           c.op("L 2 0 %s %s" % (CODE2, hx(ORIGIN))).startswith("CLAIM-ACK|1|" + CODE2) and c.op("P").startswith("PRESS 0 ") and
           c.op("C 1") == "CONFIRM 1 4")
        # H3.4: a turned card, then a nagging page
        held(now=10 * 1000000)
        c.op("C 1")
        t0 = 11 * 1000000
        ck("H3.4 a turn: no yes, the quiet time starts", c.op("Z 0 1 %d" % t0) == "CONFIRMED 0 4 0 1")
        c.op("F")
        ck("H3.4 finish keeps the quiet time", c.op("P") == "PRESS 0 1 %d 0" % t0)
        nags = [c.op("L %d 0 %s %s" % (t0 + i * 1400000, "%032x" % (0xabc0 + i), hx(ORIGIN))) for i in range(20)]
        ck("H3.4 twenty fresh codes inside the 30 s: each declined-wait, nothing held",
           all(n.startswith("CLAIM-NAK declined-wait|0|") for n in nags))
        ck("H3.4 so no card either", c.op("C 1") == "CONFIRM 0 0")
        ck("H3.4 at 29.999 s still quiet", c.op("L %d 0 %s" % (t0 + 30 * 1000000 - 1, ok_line)).startswith("CLAIM-NAK declined-wait|0|"))
        ck("H3.4 at 30 s one code is taken again", c.op("L %d 0 %s" % (t0 + 30 * 1000000, ok_line)).startswith("CLAIM-ACK|1|"))
        ck("H3.4 and one card again", c.op("C 1") == "CONFIRM 1 4")
        ck("H3.4 the quiet time is spent once", c.op("P").startswith("PRESS 0 0 "))
        ck("H3.4 a malformed line inside the quiet time is still its own NAK",
           (c.op("F"), c.op("C 1"))[0] == "FINISH 0 1 1" and c.op("L %d 0 zz" % (t0 + 31 * 1000000)).startswith("CLAIM-NAK bad-code"))
        # H3.6-H3.8: the takeover after the press
        own = '{"error":"orb_owned","message":"x","takeover":true}'
        held(); c.op("C 1"); c.op("Z 1 0 1"); c.op("S 1 1 1")
        judge(0, 409, own, now=1)
        ck("H3.6 pressed, 409 + takeover, this server's record: the takeover goes at once, no second card",
           c.op("Q %s 50000000" % hx(ORIGIN)) == "ASK 2 2" and c.op("M") == "SM 2 0 1 0" and
           re.match(r"PRESS 1 0 -?\d+ 50000000$", c.op("P")) is not None)
        ck("H3.6 the takeover's 200 is OK", judge(0, 200, OKBODY, now=50000001).startswith("OK "))
        held(); c.op("C 1"); c.op("Z 1 0 1"); c.op("S 1 1 1")
        judge(0, 409, own, now=1)
        ck("H3.7 pressed, but the record names another server: no takeover, no token sent",
           c.op("Q %s 2" % hx("https://other.example")) == "ASK 0 2" and c.op("M") == "SM 2 1 0 0")
        held(); c.op("S 0 1 0")
        judge(0, 409, own)
        ck("H3.8 unlinked, 409 + takeover: no record, no token, so no takeover (owned)", c.op("Q - 0") == "ASK 0 2")
        held(); c.op("S 0 1 0")
        judge(0, 409, own)
        ck("WL linked but never pressed (the Wi-Fi road has no cable card): its takeover asks on the glass",
           c.op("Q %s 0" % hx(ORIGIN)) == "ASK 1 3")
        c.op("F")
        ck("WL the Wi-Fi road's take starts unpressed: its takeover asks on its own card", c.op("P").startswith("PRESS 0 "))

        # ---- BF §12: sameOwner and the owner record ----
        def linked(body, takeover=False):
            held(); c.op("S 0 1 0")
            if takeover:
                judge(0, 409, '{"error":"orb_owned","takeover":true}')
                c.op("Q %s 1" % hx(ORIGIN))
                c.op("Y 1 1")
            return judge(0, 200, body, now=2)
        same = OKBODY[:-1] + ',"sameOwner":true}'
        ck("H12.8 a claim's 200 with sameOwner:true is no owner change", linked(same).startswith("OK ") and c.op("c 0") == "CHANGED 0 1")
        ck("H12.11 a site move is an owner change even with sameOwner:true", c.op("c 1") == "CHANGED 1 1")
        c.op("F")
        ck("H12.8 finish forgets sameOwner", c.op("c 0") == "CHANGED 1 0")
        ck("H12.10 a claim with no sameOwner key (a v1.9.0 site) is an owner change", linked(OKBODY).startswith("OK ") and c.op("c 0") == "CHANGED 1 0")
        for name, body in [("false", OKBODY[:-1] + ',"sameOwner":false}'), ('"true"', OKBODY[:-1] + ',"sameOwner":"true"}'),
                           ("1", OKBODY[:-1] + ',"sameOwner":1}'), ("twice", OKBODY[:-1] + ',"sameOwner":true,"sameOwner":true}'),
                           ("nested", '{"orb":{"id":"cm3x9k2l40000abcd","sameOwner":true},"token":"%s"}' % TOKEN)]:
            ck("H12.10 sameOwner %s is an owner change" % name, linked(body).startswith("OK ") and c.op("c 0").startswith("CHANGED 1 "))
        r = linked(same, takeover=True)
        ck("H12.9 a takeover's 200 saying sameOwner:true is ignored: an owner change", r.startswith("OK ") and c.op("c 0") == "CHANGED 1 0")
        held(); c.op("S 0 1 0")
        judge(0, 500, same)
        ck("H12.8 a refused answer's sameOwner is never read", c.op("c 0") == "CHANGED 1 0")
        c.op("F")
        ck("BF12 the next epoch", c.op("n 0") == "NEXT 1" and c.op("n 41") == "NEXT 42")
        ck("BF12 the next epoch never lands on the lost mark or wraps to 0",
           c.op("n 4294967294") == "NEXT 1" and c.op("n 4294967295") == "NEXT 1")
        ck("BF12 the owner record is version, epoch, owed", c.op("U 258 1") == "OREC 6 010000010201" and c.op("U 0 0") == "OREC 6 010000000000")
        ck("BF12 the record reads back", c.op("V 01deadbeef03") == "OREAD 1 3735928559 3")
        ck("BF12 owed bits the reader would refuse are never written", c.op("U 1 4") == "OREC 0 " and c.op("U 1 128") == "OREC 0 ")
        for name, rec in [("version 0", "000000000100"), ("version 2", "020000000100"), ("short", "0100000001"),
                          ("long", "01000000010000"), ("unknown owed bit", "010000000104"), ("erased", "ffffffffffff"),
                          ("empty", "-")]:
            ck("BF12 an owner record %s reads as nothing (fail closed in the glue)" % name, c.op("V " + rec) == "OREAD 0 77 77")

        # ---- BF §14: the home origin and HOME ----
        def home(o, http=0):
            return c.op("T %d %s" % (http, o if o.startswith("!") is False else o[1:]))
        ck("BF14 HOME takes CLAIM's origin, lowercased", home(hx("https://Test.TheOrb.Studio")) == "HOME OK|https://test.theorb.studio")
        ck("BF14 HOME with a port", home(hx("https://orb.example:8443")) == "HOME OK|https://orb.example:8443")
        for name, operand, http in [
            ("http in a release build", hx("http://x.example"), 0), ("http://x (A14.2's own)", hx("http://x"), 0),
            ("a path", hx("https://x.example/setup"), 0), ("a trailing slash", hx("https://x.example/"), 0),
            ("64 bytes", hx("https://" + "a" * 56), 0), ("non-hex", "zz" + hx("https://x.example")[2:], 0),
            ("odd hex", hx("https://x.example")[:-1], 0), ("a NUL byte", hx(b"https://a\x00b.example"), 0),
            ("two fields", hx("https://x.example") + " 00", 0), ("empty", "", 0), ("a dash", "-", 0),
            ("a user", hx("https://u@x.example"), 0), ("a query", hx("https://x.example?a"), 0),
            ("another scheme", hx("ftp://x.example"), 1),
        ]:
            ck("A14.2 HOME %s -> bad-origin, nothing kept" % name, home(operand, http) == "HOME HOME-NAK bad-origin|")
        ck("BF14 HOME takes http only in a dev build", home(hx("http://dev.local:3000"), 1) == "HOME OK|http://dev.local:3000")
        def lo(linked, homeo, default=ORIGIN, http=0):
            return c.op("D %d %s %s %s" % (http, hx(linked), hx(homeo), hx(default)))
        ck("A14.1 linked: the record's origin", lo("https://a.example", "https://b.example") == "LO https://a.example")
        ck("A14.1 after an unlink (no record): the home", lo("", "https://b.example") == "LO https://b.example")
        ck("A14.1 no record, no home: the build's default", lo("", "") == "LO " + ORIGIN)
        ck("A14.1 no default in the build either: nothing is called", lo("", "", default="") == "LO -")
        ck("BF14 a linked orb never falls through to the home (its record fails the grammar here)",
           lo("http://a.example", "https://b.example") == "LO -")
        ck("BF14 a home that fails the grammar is not called", lo("", "http://b.example") == "LO -")

        # ---- BF §15: the setup boot's restart after a refused claim ----
        ck("A15.1 a setup boot, owned, the station up with stored credentials: restart", c.op("I owned 1 1 1 0") == "RESTART 1")
        ck("A15.1 station down: no restart (the page says check the Wi-Fi)", c.op("I owned 1 0 1 0") == "RESTART 0")
        ck("A15.1 no stored credentials: no restart (the dial boot would come back here)", c.op("I owned 1 1 0 0") == "RESTART 0")
        ck("A15.2 a dial boot never restarts on owned (it asks)", c.op("I owned 0 1 1 0") == "RESTART 0")
        ck("A15.2 one restart per setup boot", c.op("I owned 1 1 1 1") == "RESTART 0")
        for w in ("-", "not-confirmed", "limit", "used", "expired", "no-internet", "tls", "orb-error", "busy", "owned2", "owne"):
            ck("A15.2 a claim that ended %s never restarts" % w, c.op("I %s 1 1 1 0" % w) == "RESTART 0")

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

    # BF §3: the window is gone; a linked orb asks on the glass before any call.
    core_c = code_only(files["main/net/orb_claim_core.c"])
    setup = code_only(files["main/setup/setup_view.c"])
    ck("H3.10 not-in-setup is never printed (the core, the glue, the door)",
       not any("not-in-setup" in t for t in (glue, net, core_c)))
    ck("BF3 the window is gone: no SET UP OVER USB page, row or deadline",
       not re.search(r"orb_claim_usb_window|ORB_CLAIM_USB_WINDOW_US|orb_claim_set_first_boot|PG_USB|finish on /setup|SET UP OVER USB",
                     glue + net + menu + code_only(files["main/net/orb_claim.h"])))
    ck("BF3 the door takes CLAIM in every boot (the line has no window argument)",
       re.search(r"orb_claim_core_line\(&s_sm, operand, CLAIM_ALLOW_HTTP, now_us\(\)\)", glue) is not None)
    ct = re.search(r"static void claim_task\(void \*arg\)\n\{([\s\S]*?)\n\}", glue)
    ctb = ct.group(1) if ct else ""
    ck("BF3 the task hands both steps the record-held fact",
       "const bool linked = s_linked_origin[0] != '\\0';" in ctb and "orb_claim_core_confirm(&s_sm, linked)" in ctb and
       "orb_claim_core_start(&s_sm, leased, linked, now)" in ctb)
    ck("BF3 the card is raised, and answered, before the start is asked",
       -1 < ctb.find("if (ask) confirm_card();") < ctb.find("orb_claim_core_start(") < ctb.find("if (go) run_call();"))
    cf = re.search(r"static void confirm_card\(void\)\n\{([\s\S]*?)\n\}", glue)
    cfb = cf.group(1) if cf else ""
    ck("BF3 CLAIM-CONFIRM, then K1's physical-knob card with the words file's title and body",
       re.search(r'ESP_LOGI\(TAG, "CLAIM-CONFIRM"\);\s*const orb_confirm_t a = orb_confirm_ask\(ORB_CLAIM_W_CONFIRM_TITLE, '
                 r'ORB_CLAIM_W_CONFIRM_BODY, ORB_CONFIRM_WAIT_MS\);', cfb) is not None)
    ck("BF3 only a YES lets the code go, only a turn starts the quiet time, the rest is not-confirmed",
       "orb_claim_core_confirmed(&s_sm, a == ORB_CONFIRM_YES, a == ORB_CONFIRM_NO, now_us())" in cfb and
       re.search(r'ESP_LOGI\(TAG, "CLAIM-FAIL not-confirmed"\);\s*finish\("not-confirmed"\);', cfb) is not None)
    ck("BF3 the setup screen paints K1's card and answers it from the knob driver alone",
       re.search(r"if \(orb_confirm_pending\(&ct, &cb, &cleft\)\) \{[\s\S]*?if \(press\) orb_confirm_answer\(true\);\s*"
                 r"else if \(turn \|\| hold\) orb_confirm_answer\(false\);\s*return;", setup) is not None and
       "input_router" not in setup and "const bool    press = knob_take_press();" in setup)
    ck("BF3 the setup screen's card comes before the erase card and the QR",
       -1 < setup.find("orb_confirm_pending(&ct") < setup.find("orb_sdw_glass_poll()"))
    lk = re.search(r"static void label_link\(int row, char \*out, size_t outsz, bool \*sel_hi\)\n\{([\s\S]*?)\n\}", menu)
    ck("BF3 the claim's words are a row on the LINK page",
       lk is not None and re.search(r"if \(row == 2\) \{[^}]*orb_claim_describe\(out, \(unsigned\)outsz\);", lk.group(1)) is not None and
       "static int rows_link(void) { return 4; }" in menu)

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
    ck("A13 the store writes the link (and BF13's seed order beside it) and commits them once",
       stb.count("nvs_set_blob(") == 2 and stb.count("nvs_commit(") == 1 and "nvs_set_str" not in stb and
       -1 < stb.find("nvs_set_blob(h, CLAIM_NVS_KEY, rec, n);") < stb.find("nvs_set_blob(h, ORB_STUDIO_ORDER_KEY, ord, on)") <
       stb.find("if (e == ESP_OK) e = nvs_commit(h);"))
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
       re.search(r"if \(ask == ORB_CLAIM_ASK_NO\) return word;", tb) is not None and
       re.search(r"\} else \{\s*ESP_LOGI\(TAG, \"CLAIM-CONFIRM\"\);\s*const orb_confirm_t a = orb_confirm_ask\(", tb) is not None)
    ck("H3.6 a pressed cable claim goes to the takeover call with no second card",
       re.search(r"if \(ask == ORB_CLAIM_ASK_GO\) \{[^}]*\} else \{", tb) is not None and
       tb.find("ORB_CLAIM_ASK_GO") < tb.find("load_bearer()"))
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
    ck("O4 the ask is given the stored record's origin (BF §3: a setup boot asks too)",
       "orb_claim_core_ask(&s_sm, s_linked_origin, now_us())" in glue)
    words = files["main/net/orb_claim_words.h"]
    t = re.search(r'#define ORB_CLAIM_W_TAKEOVER_TITLE "([^"]*)"', words)
    # the macro's own string pieces only (its continuation lines), not the words that follow it
    bm = re.search(r"#define ORB_CLAIM_W_TAKEOVER_BODY[ \t]*\\?\s*((?:\"[^\"]*\"[ \t]*\\?\s*)+)", words)
    b = re.findall(r'"([^"]*)"', bm.group(1)) if bm else []
    body = "".join(b)
    ct2 = re.search(r'#define ORB_CLAIM_W_CONFIRM_TITLE "([^"]*)"', words)
    cm = re.search(r"#define ORB_CLAIM_W_CONFIRM_BODY[ \t]*\\?\s*((?:\"[^\"]*\"[ \t]*\\?\s*)+)", words)
    cbody = "".join(re.findall(r'"([^"]*)"', cm.group(1))) if cm else ""
    ck("BF3 the confirm card's words fit K1's card and say what a press and a turn do",
       bool(ct2) and 0 < len(ct2.group(1)) <= 15 and 0 < len(cbody) <= 160 and
       all(32 <= ord(ch) < 127 for ch in ct2.group(1) + cbody) and "Press to" in cbody and "Turn to keep it" in cbody)
    ck("O4 the card's words fit K1's card (title <= 15, body <= 160, printable ASCII)",
       bool(t) and 0 < len(t.group(1)) <= 15 and 0 < len(body) <= 160 and all(32 <= ord(ch) < 127 for ch in t.group(1) + body))
    theme = code_only(files["main/art/orb_theme.c"])
    ra = re.search(r"static void reset_all_job\(void \*arg\)\n\{([\s\S]*?)\n\}", theme)
    rab = ra.group(1) if ra else ""
    ck("O4 the reset deletes each file without posting a clear, then clears each app inline",
       "orb_theme_delete(ent[i].id, NULL, NULL)" in rab and "clear_job(&r);" in rab and "orb_jobs_post" not in rab)
    ck("O4 the reset is one job", re.search(r"esp_err_t orb_theme_post_reset_all\(void \(\*done\)\(void\)\)\s*\{\s*return orb_jobs_post\(reset_all_job, &done, sizeof done\);", theme) is not None)
    ck("BF12 the job runs its done hook once, at its end, whatever would not go",
       re.search(r"\(some would not go\)\" : \"\"\);\s*if \(done\) done\(\);\s*$", rab) is not None)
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
        r"esp_err_t orb_claim_relink_on_radio\(const orb_claim_link_t \*link, uint8_t owed\)\n\{[\s\S]*?nvs_set_blob\(h, CLAIM_NVS_KEY, rec, n\);\s*if \(e == ESP_OK\) e = nvs_commit\(h\);[\s\S]*?s_cur = \*link;", glue) is not None)
    ck("B12 the RAM copy changes only after the commit", re.search(
        r"wipe\(rec, sizeof rec\);\s*if \(e == ESP_OK\) \{\s*if \(s_mu\) xSemaphoreTake\(s_mu, portMAX_DELAY\);\s*s_cur = \*link;", glue) is not None)

    # BF §12: the owner epoch's write order, the purge, the owed marks.
    st2 = re.search(r"void orb_claim_store_on_radio\(void\)\n\{([\s\S]*?)\n\}", glue)
    sb = st2.group(1) if st2 else ""
    ck("BF12 the store moves the epoch before it writes the link, and the link only after",
       re.search(r"if \(n\) e = owner_commit\(change, s_store_owed\);\s*if \(n && e == ESP_OK &&", sb) is not None and
       -1 < sb.find("owner_commit(") < sb.find("nvs_set_blob(h, CLAIM_NVS_KEY"))
    ck("BF12 the purge follows the committed link, before the waiter (CLAIM-OK) is let go",
       re.search(r"if \(e == ESP_OK && change && s_hooks\.owner_purge\) s_signed_out = s_hooks\.owner_purge\(\);[^;]*;\s*s_store_rc = e;\s*if \(s_store_sem\) xSemaphoreGive", sb) is not None)
    oc = re.search(r"static esp_err_t owner_commit\(bool change, uint8_t owed\)\n\{([\s\S]*?)\n\}", glue)
    ob = oc.group(1) if oc else ""
    ck("BF12 the gate's epoch moves before the owner record is written (refused from before the commit)",
       -1 < ob.find("if (change && s_hooks.owner_epoch) s_hooks.owner_epoch(next);") < ob.find("owner_write(next, o)") and
       "orb_owner_next(s_owner_epoch)" in ob and re.search(r"if \(e == ESP_OK\) \{\s*s_owner_epoch = next;", ob) is not None)
    ck("BF12 the owner record is one blob under orb.site/epoch",
       '#define CLAIM_NVS_OWNER_KEY "epoch"' in files["main/net/orb_claim.c"] and
       re.search(r"nvs_set_blob\(h, CLAIM_NVS_OWNER_KEY, rec, n\);\s*if \(e == ESP_OK\) e = nvs_commit\(h\);", glue) is not None)
    ck("BF12 a release never touches the owner record (Q9: a release alone clears nothing)",
       "CLAIM_NVS_OWNER_KEY" not in (re.search(r"void orb_claim_unlink_on_radio\(void\)\n\{([\s\S]*?)\n\}", glue) or re.search("(x)", "x")).group(1))
    ck("BF12 run_call hands the store the core's owner verdict and the reset it owes, before the store",
       re.search(r"s_store_change = orb_claim_core_owner_changed\(&s_sm, s_move_via\);\s*"
                 r"s_store_owed = s_sm\.reset \? ORB_OWNER_OWED_CONTENT : 0;", rb2) is not None and
       rb2.find("s_store_change =") < rb2.find("s_hooks.post_store()"))
    rl = re.search(r"esp_err_t orb_claim_relink_on_radio\(const orb_claim_link_t \*link, uint8_t owed\)\n\{([\s\S]*?)\n\}", glue)
    rlb = rl.group(1) if rl else ""
    ck("BF12 a handover is always an owner change: epoch first, link, then the purge",
       -1 < rlb.find("e = owner_commit(true, owed);") < rlb.find("nvs_set_blob(h, CLAIM_NVS_KEY") < rlb.find("s_hooks.owner_purge()"))
    ck("BF12 the reset's owed mark clears only from the job's end",
       "static void reset_done(void) { orb_claim_owed_done(ORB_OWNER_OWED_CONTENT); }" in glue and
       "orb_theme_post_reset_all(reset_done)" in glue and glue.count("orb_claim_owed_done(ORB_OWNER_OWED_CONTENT)") == 1)
    pr = re.search(r"static void post_reset\(void\)\n\{([\s\S]*?)\n\}", glue)
    ck("BF12 a setup boot never runs the reset (no card): the dial's boot does",
       pr is not None and re.search(r"^\s*if \(s_setup_boot\) \{[^}]*return;\s*\}", pr.group(1)) is not None)
    ini = re.search(r"void orb_claim_init\(const orb_claim_hooks_t \*hooks\)\n\{([\s\S]*?)\n\}", glue)
    ck("H12.5 a reset owed from the last boot is posted at init (never in a setup boot), and says so",
       ini is not None and re.search(r"if \(\(orb_claim_owed\(\) & ORB_OWNER_OWED_CONTENT\) && !s_setup_boot\) \{\s*"
                                     r"ESP_LOGW\(TAG, \"reset content: owed from the last boot\"\);\s*orb_claim_reset_content\(\);", ini.group(1)) is not None)
    ob2 = re.search(r"uint32_t orb_claim_owner_boot\(void\)\n\{([\s\S]*?)\n\}", glue)
    ck("BF12 an unreadable owner record fails closed (the lost epoch), a missing one is epoch 0",
       ob2 is not None and "s_owner_epoch = ORB_OWNER_EPOCH_LOST;" in ob2.group(1) and
       re.search(r"if \(e == ESP_ERR_NVS_NOT_FOUND\) \{\s*s_owner_epoch = 0;", ob2.group(1)) is not None)
    ga = re.search(r"static bool gate_auth_init\(void\)\n\{([\s\S]*?)\n\}", net)
    gab = ga.group(1) if ga else ""
    ck("H12.4 the boot reads the epoch, sets it, loads the list, then purges and writes it",
       -1 < gab.find("orb_claim_owner_boot()") < gab.find("s_auth.epoch = epoch;") < gab.find("gate_store_load_locked();") <
       gab.find("orb_auth_purge_epoch(&s_auth)") < gab.find("if (purged) gate_store_save_locked();"))
    ck("BF12 the hooks move the gate's epoch and purge under the gate's lock",
       re.search(r"static void claim_owner_epoch\(uint32_t epoch\)\n\{[^}]*xSemaphoreTake\(s_auth_mu, portMAX_DELAY\);\s*s_auth\.epoch = epoch;\s*xSemaphoreGive\(s_auth_mu\);", net) is not None and
       re.search(r"static int claim_owner_purge\(void\)\n\{[^}]*xSemaphoreTake\(s_auth_mu, portMAX_DELAY\);\s*const int purged = orb_auth_purge_epoch\(&s_auth\);\s*if \(purged\) gate_store_save_locked\(\);", net) is not None and
       ".owner_epoch = claim_owner_epoch, .owner_purge = claim_owner_purge," in net)

    # BF §15: the restart rides the claim's end, through the setup boot's one reboot door.
    cd = re.search(r"case NET_CMD_CLAIM_DONE:([\s\S]*?)break;", net)
    cdb = cd.group(1) if cd else ""
    ck("A15.1 the claim's end restarts a setup boot refused owned, after the line, through setup_reboot",
       re.search(r"if \(s_setup_boot && orb_claim_setup_restart_due\(s_sta_up, s_creds_stored\)\) \{\s*"
                 r"vTaskDelay\(pdMS_TO_TICKS\(1200\)\);\s*setup_reboot\(", cdb) is not None)
    sr = re.search(r"bool orb_claim_setup_restart_due\(bool sta_up, bool creds\)\n\{([\s\S]*?)\n\}", glue)
    srb = sr.group(1) if sr else ""
    ck("A15.2 the glue asks the core with the claim's last word, latches once, and prints SETUP-RESTART dial",
       "orb_claim_core_setup_restart(s_last, s_setup_boot, sta_up, creds, s_restarted)" in srb and
       "if (due) s_restarted = true;" in srb and 'if (due) ESP_LOGI(TAG, "SETUP-RESTART dial");' in srb and
       "!orb_claim_core_busy(&s_sm)" in srb)
    ck("A15.1 the last word is set before the claim's end is posted (finish, then post_done)",
       re.search(r"static void finish\(const char \*word\)\n\{\s*snprintf\(s_last, sizeof s_last[\s\S]*?if \(s_hooks\.post_done\) s_hooks\.post_done\(\);", glue) is not None)

    # BF §14: the home origin.
    ck("BF14 the door routes HOME to the claim module (the cable only)",
       re.search(r'vlen == 4 && !memcmp\(line, "HOME", 4\)\) \{\s*orb_claim_home_serial\(operand\);', net) is not None)
    hs = re.search(r"void orb_claim_home_serial\(const char \*operand\)\n\{([\s\S]*?)\n\}", glue)
    hsb = hs.group(1) if hs else ""
    ck("BF14 HOME is CLAIM's rule with the build's http option, and answers HOME-ACK only once stored",
       "orb_claim_core_home_line(operand, CLAIM_ALLOW_HTTP, o, sizeof o)" in hsb and
       re.search(r'const esp_err_t e = home_store\(o\);[\s\S]*e == ESP_OK \? "HOME-ACK"', hsb) is not None)
    ck("A14.3 the home is written only from the origin the orb called or the cable named, never a body field",
       sorted(re.findall(r"home_store\(([^)]*)\)", glue)) == sorted(["const char *origin", "o", "s_link->origin", "link->origin"]))
    ck("A14.3 a committed link rewrites the home, after the commit",
       re.search(r"if \(e == ESP_OK && home_store\(s_link->origin\) != ESP_OK\)", sb) is not None and
       sb.find("nvs_set_blob(h, CLAIM_NVS_KEY") < sb.find("home_store(s_link->origin)"))
    un = re.search(r"void orb_claim_unlink_on_radio\(void\)\n\{([\s\S]*?)\n\}", glue)
    ck("BF14 an unlink or a release never erases the home",
       un is not None and "CLAIM_NVS_HOME_KEY" not in un.group(1) and "s_home" not in un.group(1) and
       glue.count("nvs_erase_key(") == 1)
    ck("BF14 the home lives beside the link in orb.site, and a stored one this build refuses is none",
       '#define CLAIM_NVS_HOME_KEY  "home"' in files["main/net/orb_claim.c"] and
       "nvs_get_str(h, CLAIM_NVS_HOME_KEY, s_home, &hn) != ESP_OK || !orb_claim_origin_ok(s_home, CLAIM_ALLOW_HTTP)" in glue)

    # SM: the site move's record rules (docs/specs/sm-site-move-firmware.md §3).
    def body(sig):
        m = re.search(re.escape(sig) + r"[^{;]*\{([\s\S]*?)\n\}", glue)
        return m.group(1) if m else ""
    move = body("static void move_run(void)")
    mend = body("static void move_end(const char *from, const char *to, const char *word, const char *ua)")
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
    ck("SM/BF16 one post per ending; a failure's outcome decides whether A still owes a hearing",
       mend.count("attempt(") == 1 and re.search(r"attempt\(\"move done\"[\s\S]*?&ra\);", mend) is not None and
       "move_reported" not in mend and
       "if (orb_link_core_report_begin(&s_report, from, to, word)) orb_link_core_report_sent(&s_report, tr, status);" in mend)
    ck("BF16 the done body comes from the road's own copy of site B, never the state machine",
       "orb_link_core_move_done_body(to, s_link_body, sizeof s_link_body, word)" in mend and "s_lk" not in mend)
    ck("BF16 a failed move says so on the glass, after the link ended",
       -1 < mend.find("link_end(word);") < mend.find("if (word) move_notice(from, to, word);"))
    ck("BF16 no lease: the report is owed whole, not lost",
       'if (!(s_hooks.leased && s_hooks.leased())) { move_owe(from, to, "no-wifi"); return; }' in move)
    rr = body("static void move_report_retry(void)")
    ck("BF16 the owed report goes only to A, signed only by A's own record, and the token leaves after it",
       re.search(r'attempt\("move done", from, MOVE_DONE_PATH, s_link_body, n, s_bearer', rr) is not None and
       -1 < rr.find("memcpy(s_origin, from, sizeof s_origin);") < rr.find("load_bearer()") < rr.find('attempt("move done"') <
       rr.find("wipe(s_bearer, sizeof s_bearer);\n    xSemaphoreTake") and
       re.search(r"if \(!load_bearer\(\)\) \{\s*wipe\(s_bearer, sizeof s_bearer\);[^}]*memset\(&s_report, 0, sizeof s_report\);", rr) is not None)
    ck("BF16 the owed report waits for an idle road and a lease",
       "const bool idle = s_lk.state == ORB_LINK_IDLE && s_sm.state == ORB_CLAIM_IDLE;" in rr and
       "if (n <= 0 || !(s_hooks.leased && s_hooks.leased())) return;" in rr and
       "orb_link_core_report_sent(&s_report, tr, status);" in rr)
    ck("BF16 the claim task tries it on every wake (a poll's or check-in's kick, a lease)",
       "move_report_retry();" in ctb and "orb_claim_move_report_kick" in glue)
    ck("SM the report to A follows the record: run_call, then move_end",
       -1 < move.find("run_call();") < move.rfind("move_end(from, to, word, ua)"))
    on = body("void orb_claim_owner_notice(void)")
    ck("BF12 the glass says paired devices were signed out, only when some were, never in a setup boot",
       "if (n <= 0 || s_setup_boot) return;" in on and
       "orb_confirm_notice(ORB_CLAIM_W_SIGNED_OUT_TITLE, ORB_CLAIM_W_SIGNED_OUT_BODY, ORB_LINK_NOTICE_MS)" in on and
       "s_signed_out = s_hooks.owner_purge();" in sb)
    mn = body("static void move_notice(const char *from, const char *to, const char *word)")
    ck("BF16 the notice is the words file's, a non-ASCII name is This orb, a long one falls back to the short body",
       "ORB_LINK_W_M_FAILED_BODY" in mn and "ORB_LINK_W_M_FAILED_SHORT" in mn and "ORB_LINK_W_M_THIS_ORB" in mn and
       '!strcmp(word, "redirect") ? ORB_LINK_W_M_REDIRECT' in mn and
       "orb_confirm_notice(ORB_LINK_W_M_FAILED_TITLE, body, ORB_LINK_NOTICE_MS)" in mn)
    wds = dict(re.findall(r'#define (ORB_\w+)\s+"([^"]*)"', words))
    longest = wds.get("ORB_LINK_W_M_FAILED_SHORT", "") % ("a" * 55, max((v for k, v in wds.items() if k.startswith("ORB_LINK_W_R_")), key=len))
    ck("BF16/BF12 the notices' words fit K1's card (title <= 15, the short body <= 160 at its longest)",
       0 < len(wds.get("ORB_LINK_W_M_FAILED_TITLE", "")) <= 15 and 0 < len(wds.get("ORB_CLAIM_W_SIGNED_OUT_TITLE", "")) <= 15 and
       len(longest) <= 160 and 0 < len(wds.get("ORB_CLAIM_W_SIGNED_OUT_BODY", "")) <= 160 and
       "Phones and computers paired before are signed out." in wds.get("ORB_CLAIM_W_SIGNED_OUT_BODY", ""))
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
    # v192 §6 (ruling 5): a claim that ends with studio on opens the window through the studio's own
    # hook, and the studio is the one that says so on the glass - the claim's glue names no sentence.
    studio = code_only(read("main", "net", "orb_studio.c"))
    ck("v192 §6 the claim's done-hook opens the session it was given, in the same breath",
       re.search(r"orb_studio_link_changed\(\);[\s\S]{0,220}orb_studio_start\(false\);", net) is not None)
    ck("v192 §6 the hook is the window's mark, and it is the studio's own",
       studio.count("s_link_arms = true;") == 1 and
       re.search(r"void orb_studio_link_changed\(void\)\s*\{[\s\S]{0,400}?s_link_arms = true;\s*\}", studio) is not None)
    ck("v192 §6 ruling 5: the glass sentence is the ruling's, held the note's 8 s",
       '#define ORB_STUDIO_LINK_NOTE "Studio Mode is on for 15 minutes; send a design now"' in studio and
       re.search(r"orb_link_badge_note\(ORB_STUDIO_LINK_NOTE, (\d+)\);", studio).group(1) == "8000")
    ck("v192 §6 the claim's own files name no studio sentence",
       "ORB_STUDIO_LINK_NOTE" not in net and "Studio Mode is on" not in net + glue + menu)
    return fails


SOURCES = ["main/net/orb_claim.c", "main/net/orb_net.c", "main/Kconfig", "sdkconfig.defaults",
           "main/menu/menu_view.c", "main/CMakeLists.txt", "main/net/orb_https.c",
           "main/net/orb_claim_words.h", "main/art/orb_theme.c", "main/net/orb_claim_core.c",
           "main/setup/setup_view.c", "main/net/orb_claim.h"]

# (name, file, old, new): each must turn the suite red.
MUTANTS = [
    ("the guard dispatches a full buffer", CORE,
     "    if (!ends && cap > 1 && n >= cap - 1) {", "    if (false) {"),
    ("the guard forgets the tail", CORE, "        if (ends) g->dropping = false;\n        return false;",
     "        g->dropping = false;\n        return false;"),
    # BF §3: the claim gate
    ("BF3 the card for an unlinked orb", CORE, "if (sm->state != ORB_CLAIM_HELD || !linked || sm->pressed) return false;",
     "if (sm->state != ORB_CLAIM_HELD || sm->pressed) return false;"),
    ("BF3 a linked orb calls before the press", CORE, "    if (linked && !sm->pressed) return false;      /* BF §3: no call before the card's press */\n", ""),
    ("BF3 the press never latched", CORE, "    sm->state = ORB_CLAIM_HELD;\n    sm->pressed = true;\n", "    sm->state = ORB_CLAIM_HELD;\n"),
    ("BF3 a no lets the code go", CORE, "    if (!yes) {\n        if (turned) {", "    if (false) {\n        if (turned) {"),
    ("BF3 the takeover goes without the press", CORE, "    if (sm->pressed) {                         /* BF §3: one claim, one press */",
     "    if (true) {                         /* BF §3: one claim, one press */"),
    ("BF3 no declined-wait", CORE, '    if (sm->declined && now_us - sm->declined_us < ORB_CLAIM_DECLINED_WAIT_US) return "CLAIM-NAK declined-wait";\n', ""),
    ("BF3 a timeout starts the quiet time", CORE, "        if (turned) {                              /* a hand said no: the quiet time starts */",
     "        if (true) {                              /* a hand said no: the quiet time starts */"),
    ("BF3 finish forgets the quiet time", CORE, "    sm->pressed = false;                       /* declined and its time stay: the quiet outlives it */",
     "    sm->pressed = false; sm->declined = false;"),
    ("BF3 a newer code keeps the press", CORE, "    sm->pressed = false;\n    memcpy(sm->code, operand, ORB_CLAIM_CODE_LEN);",
     "    memcpy(sm->code, operand, ORB_CLAIM_CODE_LEN);"),
    ("BF3 CONFIRMING takes a new code", CORE, " ||\n        sm->state == ORB_CLAIM_CONFIRMING) return \"CLAIM-NAK busy\";", ") return \"CLAIM-NAK busy\";"),
    ("BF3 the glue starts as if unlinked", "main/net/orb_claim.c", "orb_claim_core_start(&s_sm, leased, linked, now)", "orb_claim_core_start(&s_sm, leased, false, now)"),
    ("BF3 the card after the start", "main/net/orb_claim.c", "        if (ask) confirm_card();                   /* up to 60 s; the press, or the claim ends */\n", ""),
    ("BF3 a timeout read as a yes", "main/net/orb_claim.c", "orb_claim_core_confirmed(&s_sm, a == ORB_CONFIRM_YES, a == ORB_CONFIRM_NO, now_us())",
     "orb_claim_core_confirmed(&s_sm, a != ORB_CONFIRM_NO, a == ORB_CONFIRM_NO, now_us())"),
    ("BF3 not-in-setup printed again", "main/net/orb_claim.c", '        ESP_LOGI(TAG, "CLAIM-FAIL orb-error");\n        return;\n    }\n    /* BF §3',
     '        ESP_LOGI(TAG, "CLAIM-NAK not-in-setup");\n        return;\n    }\n    /* BF §3'),
    ("BF3 the setup screen answers from the router", "main/setup/setup_view.c", "        if (press) orb_confirm_answer(true);",
     "        if (press || input_router_press_physical()) orb_confirm_answer(true);"),
    ("http accepted in a release build", CORE, '    else if (allow_http && !strncmp(o, "http://", 7)) h = o + 7;',
     '    else if (!strncmp(o, "http://", 7)) h = o + 7;'),
    ("a path accepted", CORE, "           c == '-' || c == '.';\n}", "           c == '-' || c == '.' || c == '/';\n}"),
    ("an origin of 64 bytes", CORE, "len > ORB_CLAIM_ORIGIN_MAX", "len > ORB_CLAIM_ORIGIN_MAX + 1"),
    ("uppercase code accepted", CORE, "(s[i] >= 'a' && s[i] <= 'f')", "(s[i] >= 'a' && s[i] <= 'f') || (s[i] >= 'A' && s[i] <= 'F')"),
    ("a different code while CALLING replaces it", CORE,
     '    if (sm->state == ORB_CLAIM_CALLING || sm->state == ORB_CLAIM_ASKING ||\n        sm->state == ORB_CLAIM_CONFIRMING) return "CLAIM-NAK busy";\n', ""),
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
    ("the setup reboot ignores the claim", "main/net/orb_net.c", "        if (orb_claim_busy()) {", "        if (false) {"),
    ("CLAIM-OK before the commit", "main/net/orb_claim.c", "if (got && s_store_rc == ESP_OK) {", "if (got) {"),
    # O4: the takeover
    ("the ask ignores the record's origin", CORE, "    if (!linked_origin || !linked_origin[0] || strcmp(linked_origin, sm->origin) != 0) return ORB_CLAIM_ASK_NO;\n", ""),
    ("the ask without the site's offer", CORE, "if (sm->state != ORB_CLAIM_CALLING || !sm->offered ||", "if (sm->state != ORB_CLAIM_CALLING ||"),
    ("a no goes on", CORE, "if (sm->state != ORB_CLAIM_ASKING || !yes) return false;", "if (sm->state != ORB_CLAIM_ASKING) return false;"),
    ("the takeover keeps the claim's clock", CORE, "    sm->call_us = now_us;                      /* the takeover call's own 90 s */\n", ""),
    ("ASKING takes a new code", CORE, "if (sm->state == ORB_CLAIM_CALLING || sm->state == ORB_CLAIM_ASKING ||",
     "if (sm->state == ORB_CLAIM_CALLING ||"),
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
    ("the setup boot never latched", "main/net/orb_net.c", "        orb_claim_set_setup_boot(s_setup_boot);   /* the setup screen paints the claim's cards */\n", ""),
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
    # BF §12
    ("BF12 a takeover vouches for the same owner", CORE, "        sm->same = !sm->takeover && orb_claim_core_flag(body, len, \"sameOwner\");",
     "        sm->same = orb_claim_core_flag(body, len, \"sameOwner\");"),
    ("BF12 a missing sameOwner means the same owner", CORE, "        sm->same = !sm->takeover && orb_claim_core_flag(body, len, \"sameOwner\");",
     "        sm->same = !sm->takeover;"),
    ("BF12 a move vouched for by B", CORE, "    return !(sm->same && !sm->takeover && !move);", "    return !(sm->same && !sm->takeover);"),
    ("BF12 finish keeps sameOwner", CORE, "    sm->same = false;\n}", "}"),
    ("BF12 the next epoch is the lost mark", CORE, "    return (n == 0u || n == ORB_OWNER_EPOCH_LOST) ? 1u : n;", "    return n == 0u ? 1u : n;"),
    ("BF12 the owner record takes any owed bits", CORE, "    if (!b || n != ORB_OWNER_REC_LEN || b[0] != 1 ||\n        (b[5] & (uint8_t)~(ORB_OWNER_OWED_CONTENT | ORB_OWNER_OWED_WIFI)))",
     "    if (!b || n != ORB_OWNER_REC_LEN || b[0] != 1)"),
    ("BF12 the link before the epoch", "main/net/orb_claim.c", "    if (n) e = owner_commit(change, s_store_owed);   /* BF §12: the epoch before the link */\n", ""),
    ("BF12 no purge after the commit", "main/net/orb_claim.c", "    if (e == ESP_OK && change && s_hooks.owner_purge) s_signed_out = s_hooks.owner_purge();\n", ""),
    ("BF12 the gate's epoch after the record", "main/net/orb_claim.c",
     "    if (change && s_hooks.owner_epoch) s_hooks.owner_epoch(next);\n    const esp_err_t e = owner_write(next, o);",
     "    const esp_err_t e = owner_write(next, o);\n    if (change && s_hooks.owner_epoch) s_hooks.owner_epoch(next);"),
    ("BF12 the move counted as the same owner", "main/net/orb_claim.c", "orb_claim_core_owner_changed(&s_sm, s_move_via)", "orb_claim_core_owner_changed(&s_sm, false)"),
    ("BF12 the handover's purge dropped", "main/net/orb_claim.c", "        if (s_hooks.owner_purge) s_signed_out = s_hooks.owner_purge();   /* BF §12: before the new token's first call */\n", ""),
    ("BF12 the reset runs in a setup boot", "main/net/orb_claim.c", "    if (s_setup_boot) {\n        ESP_LOGI(TAG, \"reset content: owed;", "    if (false) {\n        ESP_LOGI(TAG, \"reset content: owed;"),
    ("BF12 the owed reset forgotten at boot", "main/net/orb_claim.c", "        orb_claim_reset_content();                  /* BF §12 H12.5: before the dial's first theme */\n", ""),
    ("BF12 an unreadable owner record trusted as 0", "main/net/orb_claim.c", "            s_owner_epoch = ORB_OWNER_EPOCH_LOST;", "            s_owner_epoch = 0;"),
    ("BF12 the job never clears its mark", "main/art/orb_theme.c", "    if (done) done();\n", ""),
    ("BF12 the boot loads the list before the epoch", "main/net/orb_net.c", "    s_auth.epoch = epoch;\n    gate_store_load_locked();", "    gate_store_load_locked();\n    s_auth.epoch = epoch;"),
    ("BF12 the boot never purges", "main/net/orb_net.c", "    const int purged = orb_auth_purge_epoch(&s_auth);\n    if (purged) gate_store_save_locked();\n    xSemaphoreGive(s_auth_mu);\n    if (purged)\n",
     "    const int purged = 0;\n    xSemaphoreGive(s_auth_mu);\n    if (purged)\n"),
    # BF §15
    ("BF15 a dial boot restarts", CORE, "return word && !strcmp(word, \"owned\") && setup_boot && sta_up && creds && !restarted;",
     "return word && !strcmp(word, \"owned\") && sta_up && creds && !restarted;"),
    ("BF15 a restart with no station", CORE, "return word && !strcmp(word, \"owned\") && setup_boot && sta_up && creds && !restarted;",
     "return word && !strcmp(word, \"owned\") && setup_boot && creds && !restarted;"),
    ("BF15 restarts forever", CORE, "return word && !strcmp(word, \"owned\") && setup_boot && sta_up && creds && !restarted;",
     "return word && !strcmp(word, \"owned\") && setup_boot && sta_up && creds;"),
    ("BF15 any refusal restarts", CORE, "return word && !strcmp(word, \"owned\") && setup_boot", "return word && setup_boot"),
    ("BF15 the boot never latches its one restart", "main/net/orb_claim.c", "    if (due) s_restarted = true;\n", ""),
    ("BF15 the claim's end never restarts", "main/net/orb_net.c",
     "            if (s_setup_boot && orb_claim_setup_restart_due(s_sta_up, s_creds_stored)) {", "            if (false) {"),
    # BF §14
    ("BF14 HOME takes http in a release build", CORE, "    if (unhex(operand, strlen(operand), out, cap) < 0 || !orb_claim_origin_ok(out, allow_http)) {",
     "    if (unhex(operand, strlen(operand), out, cap) < 0 || !orb_claim_origin_ok(out, true)) {"),
    ("BF14 a refused HOME keeps its bytes", CORE, "        out[0] = '\\0';\n        return \"HOME-NAK bad-origin\";\n    }", "        return \"HOME-NAK bad-origin\";\n    }"),
    ("BF14 the home before the record", CORE, "    const char *o = linked && linked[0] ? linked : home && home[0] ? home : def;",
     "    const char *o = home && home[0] ? home : linked && linked[0] ? linked : def;"),
    ("BF14 the home skipped", CORE, "    const char *o = linked && linked[0] ? linked : home && home[0] ? home : def;",
     "    const char *o = linked && linked[0] ? linked : def;"),
    ("BF14 a linked orb falls through", CORE, "    return o && orb_claim_origin_ok(o, allow_http) ? o : NULL;",
     "    return o && orb_claim_origin_ok(o, allow_http) ? o : (home && home[0] ? home : def);"),
    ("BF14 HOME ignores the build's http option", "main/net/orb_claim.c", "orb_claim_core_home_line(operand, CLAIM_ALLOW_HTTP, o, sizeof o)",
     "orb_claim_core_home_line(operand, true, o, sizeof o)"),
    ("BF14 the release erases the home", "main/net/orb_claim.c", "        e = nvs_erase_key(h, CLAIM_NVS_KEY);\n",
     "        e = nvs_erase_key(h, CLAIM_NVS_KEY);\n        (void)nvs_erase_key(h, CLAIM_NVS_HOME_KEY);\n"),
    ("BF14 a link never moves the home", "main/net/orb_claim.c",
     "    if (e == ESP_OK && home_store(s_link->origin) != ESP_OK) ESP_LOGW(TAG, \"home: the new link's origin was not stored\");\n", ""),
    # SM: the site move's record rules (docs/specs/sm-site-move-firmware.md)
    ("SM the gone move rewinds the origin anyway", "main/net/orb_claim.c",
     "    if (word) {\n        xSemaphoreTake(s_mu, portMAX_DELAY);\n        snprintf(s_origin, sizeof s_origin, \"%s\", from);   /* home: the next call's default */\n",
     "    snprintf(s_origin, sizeof s_origin, \"%s\", from);\n    if (word) {\n        xSemaphoreTake(s_mu, portMAX_DELAY);\n"),
    ("SM the road runs without A's token", "main/net/orb_claim.c",
     "    if (!load_bearer()) { link_end(\"orb-error\"); return; }\n", ""),
    ("SM the move's bar is left up after the claim", "main/net/orb_claim.c",
     "    s_move_via = false;\n    s_link_via = false;", "    s_link_via = false;"),
    ("SM A's token stored in the record", "main/net/orb_claim.c",
     "    wipe(s_bearer, sizeof s_bearer);                   /* A's token: kept only until this report */",
     "    memcpy(s_cur.token, s_bearer + 7, ORB_CLAIM_TOKEN_LEN);\n    wipe(s_bearer, sizeof s_bearer);"),
    ("SM an unlink leaves the RAM bearer behind", "main/net/orb_claim.c",
     "    wipe(s_bearer, sizeof s_bearer);   /* SM: the record is gone, so its RAM bearer is gone too */\n", ""),
    ("BF16 the done body from the state machine again", "main/net/orb_claim.c",
     "orb_link_core_move_done_body(to, s_link_body, sizeof s_link_body, word)",
     "orb_link_core_move_done_body(s_lk.move ? s_lk.move_origin : NULL, s_link_body, sizeof s_link_body, word)"),
    ("BF16 a failure is not owed", "main/net/orb_claim.c",
     "        if (orb_link_core_report_begin(&s_report, from, to, word)) orb_link_core_report_sent(&s_report, tr, status);\n", ""),
    ("BF16 the owed report signed without the record's check", "main/net/orb_claim.c",
     "    memcpy(s_origin, from, sizeof s_origin);           /* load_bearer's origin check: site A */\n", ""),
    ("BF16 no notice on the glass", "main/net/orb_claim.c", "    if (word) move_notice(from, to, word);\n", ""),
    ("BF16 the retry never runs", "main/net/orb_claim.c", "        move_report_retry();                       /* BF §16: a failed move's report A has not heard */\n", ""),
    ("BF12 the signed-out line in a setup boot", "main/net/orb_claim.c", "    if (n <= 0 || s_setup_boot) return;", "    if (n <= 0) return;"),
    ("BF16 the retry keeps A's token", "main/net/orb_claim.c",
     "    wipe(s_bearer, sizeof s_bearer);\n    xSemaphoreTake(s_mu, portMAX_DELAY);\n    orb_link_core_report_sent(&s_report, tr, status);",
     "    xSemaphoreTake(s_mu, portMAX_DELAY);\n    orb_link_core_report_sent(&s_report, tr, status);"),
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
