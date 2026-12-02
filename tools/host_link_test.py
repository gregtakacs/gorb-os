#!/usr/bin/env python3
"""host_link_test.py — Settings -> LINK TO ACCOUNT, the Wi-Fi link
(docs/specs/wl-wifi-link-firmware.md; the contract is orb-os-net docs/specs/wl-wifi-link-design.md),
on host gcc.

main/net/orb_link_core.c is every decision the link makes: the start call's body and the
judgement of its answer, the RAM-only state machine, the poll's body, the judgement of each poll
answer (RFC 8628's words) and its bounded pace, the approved answer that hands an O2 setup code to
O1's claim machine (orb_claim_core_take), and what the glass shows. It is pure C with the clock
passed in, so it is compiled VERBATIM here beside main/net/orb_claim_core.c and main/app/orb_json.c
and a harness that drives every hostile case of the spec's §6 table — no radio, no site.

The lints then pin what a host build cannot see: only a physical press starts a link; the codes
never reach a log or a print and no LAN handler reaches the link; the default site is a Kconfig
string and no C file names a host; the card names the account and the claim is taken only on its
yes; O4's card is worded for this road; the page's words come from the words file; the QR holds the
longest link; the menu put away stops the link. --mutations proves the checks bite.

Run:  python3 tools/host_link_test.py              (rc 0 = pass)
      python3 tools/host_link_test.py --mutations  (also prove the checks bite)
"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
NET = os.path.join(ROOT, "main", "net")
CORE = os.path.join(NET, "orb_link_core.c")
CLAIM_CORE = os.path.join(NET, "orb_claim_core.c")
JSON = os.path.join(ROOT, "main", "app", "orb_json.c")

HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "orb_link_core.h"
#include "orb_claim_core.h"

static orb_link_sm_t sm;
static orb_claim_sm_t claim;
static orb_link_report_t rep;                   /* BF §16 */
static const uint8_t MAC[6] = { 0xaa, 0xbb, 0xcc, 0xdd, 0xee, 0xff };

static int unhexb(const char *h, char *out, size_t cap)
{
    size_t n = strlen(h);
    if (n == 1 && h[0] == '-') { out[0] = 0; return 0; }
    if (n % 2 || n / 2 >= cap) return -1;
    for (size_t i = 0; i < n / 2; i++) { unsigned v; if (sscanf(h + 2 * i, "%2x", &v) != 1) return -1; out[i] = (char)v; }
    out[n / 2] = 0;
    return (int)(n / 2);
}

static void puthex(const char *s, size_t n)
{
    if (!n) { fputs("-", stdout); return; }
    for (size_t i = 0; i < n; i++) printf("%02x", (unsigned char)s[i]);
}

static void put(const char *s) { puthex(s, strlen(s)); }

/* One op per stdin line; every answer is one stdout line. */
int main(void)
{
    static char ln[8192], a1[4096], a2[512], a3[512], a4[512];
    orb_link_core_init(&sm);
    orb_claim_core_init(&claim);
    while (fgets(ln, sizeof ln, stdin)) {
        ln[strcspn(ln, "\n")] = 0;
        char op[4] = {0};
        int off = 0;
        if (sscanf(ln, "%3s%n", op, &off) != 1) { puts("BAD"); continue; }
        const char *a = ln + off + (ln[off] == ' ');
        if (!strcmp(op, "I")) {
            orb_link_core_init(&sm);
            orb_claim_core_init(&claim);
            puts("OK");
        } else if (!strcmp(op, "B")) {                    /* B <now> */
            long long now; sscanf(a, "%lld", &now);
            const bool r = orb_link_core_begin(&sm, now);
            printf("BEGIN %d %d\n", r, sm.state);
        } else if (!strcmp(op, "C")) {
            const bool r = orb_link_core_cancel(&sm);
            printf("CANCEL %d %d\n", r, sm.state);
        } else if (!strcmp(op, "F")) {
            orb_link_core_finish(&sm);
            printf("FINISH %d\n", sm.state);
        } else if (!strcmp(op, "S")) {                    /* S <now> <tr> <status> <ra> <http> <over> <hex> */
            long long now; int tr, st, http, over; unsigned ra; char hx[8192];
            if (sscanf(a, "%lld %d %d %u %d %d %8191s", &now, &tr, &st, &ra, &http, &over, hx) != 7) { puts("BAD"); continue; }
            int n = unhexb(hx, a1, sizeof a1); if (n < 0) { puts("BAD"); continue; }
            uint32_t retry = 0;
            const char *w = orb_link_core_started(&sm, tr, st, n ? a1 : NULL, (size_t)n, over, ra, http, now, &retry);
            printf("START %s %u %d\n", w ? w : "-", retry, sm.state);
        } else if (!strcmp(op, "P")) {                    /* P <now> <tr> <status> <ra> <over> <hex> */
            long long now; int tr, st, over; unsigned ra; char hx[8192];
            if (sscanf(a, "%lld %d %d %u %d %8191s", &now, &tr, &st, &ra, &over, hx) != 6) { puts("BAD"); continue; }
            int n = unhexb(hx, a1, sizeof a1); if (n < 0) { puts("BAD"); continue; }
            const char *w = NULL;
            const int go = orb_link_core_polled(&sm, tr, st, n ? a1 : NULL, (size_t)n, over, ra, now, &w);
            printf("POLL %d %s %d %u %lld %d\n", go, w ? w : "-", sm.state, sm.interval_s, (long long)sm.next_us, sm.fails);
        } else if (!strcmp(op, "D")) {                    /* D <now> */
            long long now; sscanf(a, "%lld", &now);
            printf("DUE %d %d\n", orb_link_core_due(&sm, now), orb_link_core_expired(&sm, now));
        } else if (!strcmp(op, "A")) {                    /* A <yes> */
            int yes; sscanf(a, "%d", &yes);
            const bool r = orb_link_core_answered(&sm, yes);
            printf("ANS %d %d ", r, sm.state); put(sm.code); puts("");
        } else if (!strcmp(op, "V")) {
            printf("SM %d ", sm.state);
            put(sm.user); putchar(' '); put(sm.device); putchar(' '); put(sm.uri); putchar(' ');
            put(sm.code); putchar(' '); put(sm.account);
            printf(" %lld %lld %u %d\n", (long long)sm.until_us, (long long)sm.next_us, sm.interval_s, sm.fails);
        } else if (!strcmp(op, "Q")) {
            char q[ORB_LINK_QR_MAX + 1]; orb_link_core_qr_text(&sm, q, sizeof q);
            char t[ORB_LINK_URI_MAX + 1]; orb_link_core_typed(&sm, t, sizeof t);
            fputs("QR ", stdout); put(q); putchar(' '); put(t); puts("");
        } else if (!strcmp(op, "K")) {                    /* K <cap> <fmt> <acct> <nohandle> <origin> (hex) */
            unsigned cap; char f[512], b[512], c[512], d[512];
            if (sscanf(a, "%u %511s %511s %511s %511s", &cap, f, b, c, d) != 5) { puts("BAD"); continue; }
            if (unhexb(f, a1, sizeof a1) < 0 || unhexb(b, a2, sizeof a2) < 0 || unhexb(c, a3, sizeof a3) < 0 ||
                unhexb(d, a4, sizeof a4) < 0) { puts("BAD"); continue; }
            char out[512];
            if (cap > sizeof out) cap = sizeof out;
            const int n = orb_link_core_card(out, cap, a1, a2, a3, a4);
            printf("CARD %d ", n); if (n > 0) put(out); else fputs("-", stdout); puts("");
        } else if (!strcmp(op, "SB")) {                   /* SB <cap> <name> <fw> (hex) */
            unsigned cap; char nm[512], fw[512];
            if (sscanf(a, "%u %511s %511s", &cap, nm, fw) != 3) { puts("BAD"); continue; }
            if (unhexb(nm, a2, sizeof a2) < 0 || unhexb(fw, a3, sizeof a3) < 0) { puts("BAD"); continue; }
            char out[1024];
            if (cap > sizeof out) cap = sizeof out;
            const int n = orb_link_core_start_body(out, cap, MAC, a3, a2);
            printf("SBODY %d ", n); if (n > 0) put(out); else fputs("-", stdout); puts("");
        } else if (!strcmp(op, "PB")) {
            char out[ORB_LINK_BODY_MAX];
            const int n = orb_link_core_poll_body(&sm, out, sizeof out, MAC);
            printf("PBODY %d ", n); if (n > 0) put(out); else fputs("-", stdout); puts("");
        } else if (!strcmp(op, "G")) {                    /* G <u|d|r|R|a> <hex> */
            char kind[4]; char hx[1024];
            if (sscanf(a, "%3s %1023s", kind, hx) != 2 || unhexb(hx, a1, sizeof a1) < 0) { puts("BAD"); continue; }
            bool r = false;
            if (kind[0] == 'u') r = orb_link_user_ok(a1);
            else if (kind[0] == 'd') r = orb_link_device_ok(a1);
            else if (kind[0] == 'r') r = orb_link_uri_ok(a1, false);
            else if (kind[0] == 'R') r = orb_link_uri_ok(a1, true);
            else if (kind[0] == 'a') r = orb_link_account_ok(a1);
            printf("OK %d\n", r);
        } else if (!strcmp(op, "TK")) {                   /* TK <now> <http> <code> <origin> (hex) */
            long long now; int http; char c[512], o[512];
            if (sscanf(a, "%lld %d %511s %511s", &now, &http, c, o) != 4 || unhexb(c, a2, sizeof a2) < 0 ||
                unhexb(o, a3, sizeof a3) < 0) { puts("BAD"); continue; }
            const bool r = orb_claim_core_take(&claim, a2, a3, http, now);
            printf("TAKE %d %d ", r, claim.state); put(claim.code); putchar(' '); put(claim.origin);
            printf(" %lld\n", (long long)claim.call_us);
        } else if (!strcmp(op, "TH")) {                   /* TH <code> <hex-origin>: a cable CLAIM line (BF §3: no window) */
            const char *r = orb_claim_core_line(&claim, a, false, 0);
            printf("LINE %s\n", r);
        } else if (!strcmp(op, "TL")) {
            char t[8]; orb_link_core_tail(MAC, t, sizeof t);
            printf("TAIL %s\n", t);
        } else if (!strcmp(op, "MB")) {                   /* SM: MB <now> <origin-hex> */
            long long now; char o[512];
            if (sscanf(a, "%lld %511s", &now, o) != 2 || unhexb(o, a1, sizeof a1) < 0) { puts("BAD"); continue; }
            const bool r = orb_link_core_move_begin(&sm, a1, now);
            printf("MOVBEGIN %d %d ", r, sm.state); put(sm.move_origin); printf(" %d\n", sm.move);
        } else if (!strcmp(op, "CB")) {                   /* SM: CB <now> — the move/code body */
            long long now; sscanf(a, "%lld", &now);
            char out[1024];
            const int n = orb_link_core_move_code_body(&sm, out, sizeof out, now);
            printf("CBODY %d ", n); if (n > 0) puthex(out, (size_t)n); else fputs("-", stdout); puts("");
        } else if (!strcmp(op, "MR")) {                   /* SM: MR <tr> <st> <ra> — A's move/code answer */
            int tr, st; unsigned ra;
            if (sscanf(a, "%d %d %u", &tr, &st, &ra) != 3) { puts("BAD"); continue; }
            uint32_t retry = 0;
            const char *w = orb_link_core_move_reported(&sm, tr, st, ra, &retry);
            printf("MREP %s %u\n", w ? w : "-", retry);
        } else if (!strcmp(op, "DB")) {                   /* SM: DB <failed-hex|-> — the move/done body */
            char f[512];
            if (sscanf(a, "%511s", f) != 1 || unhexb(f, a1, sizeof a1) < 0) { puts("BAD"); continue; }
            char out[1024];
            const int n = orb_link_core_move_done_body(sm.move ? sm.move_origin : NULL, out, sizeof out, a1[0] ? a1 : NULL);
            printf("DBODY %d ", n); if (n > 0) puthex(out, (size_t)n); else fputs("-", stdout); puts("");
        } else if (!strcmp(op, "DT")) {                   /* BF §16: DT <to-hex|-> <failed-hex|-> — from the road's copy */
            char t[512], f[512];
            if (sscanf(a, "%511s %511s", t, f) != 2 || unhexb(t, a2, sizeof a2) < 0 || unhexb(f, a1, sizeof a1) < 0) { puts("BAD"); continue; }
            char out[1024];
            const int n = orb_link_core_move_done_body((const char *)a2, out, sizeof out, a1[0] ? a1 : NULL);
            printf("DBODY %d ", n); if (n > 0) puthex(out, (size_t)n); else fputs("-", stdout); puts("");
        } else if (!strcmp(op, "RB")) {                   /* BF §16: RB <from-hex> <to-hex> <word-hex> — a report owed */
            char fr[512], t[512], w[512];
            if (sscanf(a, "%511s %511s %511s", fr, t, w) != 3 || unhexb(fr, a3, sizeof a3) < 0 ||
                unhexb(t, a2, sizeof a2) < 0 || unhexb(w, a1, sizeof a1) < 0) { puts("BAD"); continue; }
            const bool ok = orb_link_core_report_begin(&rep, (const char *)a3, (const char *)a2, (const char *)a1);
            printf("RBEGIN %d %d %d\n", ok, rep.pending, rep.tries);
        } else if (!strcmp(op, "RS")) {                   /* BF §16: RS <transport> <status> — one post's outcome */
            int tr, st;
            if (sscanf(a, "%d %d", &tr, &st) != 2) { puts("BAD"); continue; }
            orb_link_core_report_sent(&rep, tr, st);
            char out[256];
            const int n = orb_link_core_report_body(&rep, out, sizeof out);
            printf("RSENT %d %d ", rep.pending, rep.tries); if (n > 0) puthex(out, (size_t)n); else fputs("-", stdout); puts("");
        } else if (!strcmp(op, "MH")) {                   /* SM: MH <cap> <fmt-hex> — the moving header */
            unsigned cap; char fm[512];
            if (sscanf(a, "%u %511s", &cap, fm) != 2 || unhexb(fm, a1, sizeof a1) < 0) { puts("BAD"); continue; }
            char out[512];
            if (cap > sizeof out) cap = sizeof out;
            const bool r = orb_link_core_move_header(&sm, a1, out, cap);
            printf("HDR %d ", r); if (r) put(out); else fputs("-", stdout); puts("");
        } else {
            puts("BAD");
        }
        fflush(stdout);
    }
    return 0;
}
"""


def build(core_src=None, out_dir=None, strict=True):
    """Compile the link core (or a mutated copy) + the claim core + orb_json + the harness; the
    binary's path. A mutant builds without -Werror, so it is judged by what it does."""
    d = out_dir or tempfile.mkdtemp(prefix="link-")
    core = os.path.join(d, "orb_link_core.c")
    with open(core, "w") as f:
        f.write(core_src if core_src is not None else open(CORE).read())
    h = os.path.join(d, "harness.c")
    with open(h, "w") as f:
        f.write(HARNESS)
    exe = os.path.join(d, "link")
    cmd = ["gcc", "-std=c11", "-O1", "-g", "-Wall", "-Wextra"] + (["-Werror"] if strict else []) + [
        "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-I", NET, "-I", os.path.join(ROOT, "main", "app"),
        "-o", exe, h, core, CLAIM_CORE, JSON]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("COMPILE failed:\n" + r.stderr[-3000:])
    return exe


class Link:
    """One harness process: the state machines persist across ops."""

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


def unhx(s):
    return "" if s == "-" else bytes.fromhex(s).decode("latin1")


S = 1000000
DEVICE = "Ab0_-" + "x" * 38                   # 43 base64url
USER = "BCDF-GHJK"
URI = "https://theorb.studio/link"
CODE = "0123456789abcdef0123456789abcdef"
ORIGIN = "https://theorb.studio"
T_STATUS, T_CONNECT, T_TLS, T_LOST, T_NOMEM = 0, 1, 2, 3, 4
GO_WAIT, GO_ASK, GO_END, GO_MOVE = 0, 1, 2, 3
IDLE, STARTING, SHOWING, ASKING, CLAIMING = 0, 1, 2, 3, 4


def start_ok(**kw):
    body = {"deviceCode": DEVICE, "userCode": USER, "verificationUri": URI, "expiresIn": 600, "interval": 5}
    body.update(kw)
    import json
    return json.dumps({k: v for k, v in body.items() if v is not ...}, separators=(",", ":"))


def core_checks(exe):
    """Every core case of the spec's §6 table. Returns a list of failed check names."""
    fails = []

    def ck(name, ok):
        if not ok:
            fails.append(name)

    c = Link(exe)

    def fresh(now=0):
        c.op("I")
        return c.op("B %d" % now)

    def start(body, now=1 * S, tr=T_STATUS, st=200, ra=0, http=0, over=0):
        return c.op("S %d %d %d %d %d %d %s" % (now, tr, st, ra, http, over, hx(body)))

    def showing(now=1 * S, **kw):
        fresh(0)
        return start(start_ok(**kw), now=now)

    def poll(body, now, tr=T_STATUS, st=400, ra=0, over=0):
        r = c.op("P %d %d %d %d %d %s" % (now, tr, st, ra, over, hx(body))).split()
        return int(r[1]), r[2], int(r[3]), int(r[4]), int(r[5]), int(r[6])   # go word state interval next fails

    def err(w):
        return '{"error":"%s","message":"x"}' % w

    try:
        # ---- the machine's edges ----
        c.op("I")
        ck("begin from IDLE", c.op("B 0") == "BEGIN 1 1")
        ck("a second begin while one runs is refused", c.op("B 5") == "BEGIN 0 1")
        ck("cancel stops a running link", c.op("C") == "CANCEL 1 0")
        ck("cancel with nothing running says so", c.op("C") == "CANCEL 0 0")

        # ---- F3: the start's answer ----
        ck("F3 a good start shows the code", showing() == "START - 0 2")
        v = c.op("V").split()
        ck("F3 the codes and the address are kept", unhx(v[2]) == USER and unhx(v[3]) == DEVICE and unhx(v[4]) == URI)
        ck("F3 the code lives expiresIn from the press", int(v[7]) == 600 * S)
        ck("F3 the first poll is one interval on", int(v[8]) == 1 * S + 5 * S and int(v[9]) == 5)
        bad = {
            "no deviceCode": start_ok(deviceCode=...),
            "no userCode": start_ok(userCode=...),
            "no verificationUri": start_ok(verificationUri=...),
            "no expiresIn": start_ok(expiresIn=...),
            "deviceCode of 42": start_ok(deviceCode=DEVICE[:42]),
            "deviceCode of 44": start_ok(deviceCode=DEVICE + "x"),
            "deviceCode with a dot": start_ok(deviceCode="." + DEVICE[1:]),
            "userCode lowercase": start_ok(userCode="bcdf-ghjk"),
            "userCode with a vowel": start_ok(userCode="BCDF-GHJA"),
            "userCode without the dash": start_ok(userCode="BCDFGHJKL"),
            "userCode of 10": start_ok(userCode="BCDF-GHJKL"),
            "userCode with a digit": start_ok(userCode="BCD1-GHJK"),
            "verificationUri http": start_ok(verificationUri="http://theorb.studio/link"),
            "verificationUri another path": start_ok(verificationUri="https://theorb.studio/login"),
            "verificationUri a path and more": start_ok(verificationUri="https://theorb.studio/x/link"),
            "verificationUri with userinfo": start_ok(verificationUri="https://a@theorb.studio/link"),
            "verificationUri with a query": start_ok(verificationUri="https://theorb.studio/link?c=1"),
            "verificationUri of 69": start_ok(verificationUri="https://" + "a" * 53 + ".st/link"),
            "expiresIn 0": start_ok(expiresIn=0),
            "expiresIn 59": start_ok(expiresIn=59),
            "expiresIn 1801": start_ok(expiresIn=1801),
            "expiresIn a string": start_ok(expiresIn="600"),
            "expiresIn 600.5": start_ok(expiresIn=600.5),
            "expiresIn 1e300": start_ok(expiresIn=1e300),
            "interval 0": start_ok(interval=0),
            "interval 61": start_ok(interval=61),
            "interval a string": start_ok(interval="5"),
        }
        for name, body in bad.items():
            fresh()
            r = start(body)
            ck("F3 %s is a broken answer" % name, r == "START server 0 0")
            ck("F3 %s leaves no code" % name, c.op("Q") == "QR - -")
        for name, body in {
            "trailing bytes": start_ok() + "x",
            "an array": "[" + start_ok() + "]",
            "a second deviceCode": start_ok()[:-1] + ',"deviceCode":"%s"}' % DEVICE,
            "a second userCode": start_ok()[:-1] + ',"userCode":"BCDF-GHJL"}',
            "a NUL escape": start_ok()[:-1] + ',"x":"\\u0000"}',
            "not JSON": "<html>",
        }.items():
            fresh()
            ck("F3 %s is a broken answer" % name, start(body) == "START server 0 0")
        fresh()
        ck("F3 an answer over 1 KiB is a broken answer", start(start_ok(), over=1) == "START server 0 0")
        fresh()
        ck("F3 unknown keys are ignored", start(start_ok()[:-1] + ',"x":{"y":[1,2]},"verificationUriComplete":"z"}') == "START - 0 2")
        fresh()
        ck("F3 interval absent reads as 5", start(start_ok(interval=...)) == "START - 0 2" and c.op("V").split()[9] == "5")
        fresh()
        ck("F3 http let through only for a dev build",
           start(start_ok(verificationUri="http://laptop.lan:3000/link"), http=1) == "START - 0 2")
        fresh()
        ck("F3 a port is fine", start(start_ok(verificationUri="https://site.test:8443/link")) == "START - 0 2")
        fresh()
        ck("F3 a 68-byte address is fine", start(start_ok(verificationUri="https://" + "a" * 52 + ".st/link")) == "START - 0 2")
        # the start's statuses
        for st, want in ((400, "refused"), (413, "refused"), (415, "refused"), (404, "server"), (500, "server"),
                         (302, "redirect"), (503, "busy"), (401, "server")):
            fresh()
            ck("F3 the start's %d ends %s" % (st, want), start("", st=st) == "START %s 0 0" % want)
        fresh()
        ck("F3 a 429 is tried once more after Retry-After", start("", st=429, ra=7) == "START - 7000 1")
        ck("F3 a second 429 ends busy", start("", st=429, ra=7) == "START busy 0 0")
        fresh()
        ck("F3 a 429's Retry-After is capped at 30", start("", st=429, ra=600) == "START - 30000 1")
        fresh()
        ck("F3 a 429 with no Retry-After waits 5", start("", st=429, ra=0) == "START - 5000 1")
        fresh()
        ck("F3 a connect failure is tried once more", start("", tr=T_CONNECT, st=0) == "START - 3000 1")
        ck("F3 a second connect failure ends no-internet", start("", tr=T_CONNECT, st=0) == "START no-internet 0 0")
        fresh()
        ck("F3 a TLS failure ends tls, no retry", start("", tr=T_TLS, st=0) == "START tls 0 0")
        fresh()
        ck("F3/A14.4 a lost request (a header timeout) is never re-sent, and is site-silent, not no-internet",
           start("", tr=T_LOST, st=0) == "START site-silent 0 0")
        fresh()
        ck("F3 no memory ends orb-error", start("", tr=T_NOMEM, st=0) == "START orb-error 0 0")
        c.op("I")
        ck("F3 an answer for a link that was stopped is not acted on", start(start_ok()) == "START orb-error 0 0")

        # ---- F5: the pace, its floor and cap, the deadline ----
        showing(interval=1)
        ck("F5 the interval is floored at 5", c.op("V").split()[9] == "5")
        showing(interval=60)
        ck("F5 an interval of 60 is kept", c.op("V").split()[9] == "60")
        showing(expiresIn=1800)
        ck("F5 the orb gives up at 15 minutes whatever the site says", int(c.op("V").split()[7]) == 900 * S)
        showing()
        ck("F5 not due before the interval", c.op("D %d" % (5 * S)) == "DUE 0 0")
        ck("F5 due at the interval", c.op("D %d" % (6 * S)) == "DUE 1 0")
        ck("F5 not expired at 9:59", c.op("D %d" % (599 * S)) == "DUE 1 0")
        ck("F5 expired at 10:00", c.op("D %d" % (600 * S)) == "DUE 0 1")
        showing(expiresIn=1800)
        ck("F5 not expired at 14:59", c.op("D %d" % (899 * S)) == "DUE 1 0")
        ck("F5 expired at 15:00", c.op("D %d" % (900 * S)) == "DUE 0 1")
        showing()
        r = poll(err("authorization_pending"), now=600 * S)
        ck("F5 a poll answered after the deadline ends expired", r[0] == GO_END and r[1] == "expired")

        # ---- F4: the poll's answers ----
        showing()
        r = poll(err("authorization_pending"), now=6 * S)
        ck("F4 pending waits one interval", r[0] == GO_WAIT and r[2] == SHOWING and r[4] == 11 * S and r[3] == 5)
        r = poll(err("slow_down"), now=11 * S)
        ck("F4 slow_down adds 5 s", r[0] == GO_WAIT and r[3] == 10 and r[4] == 21 * S)
        for i in range(20):
            r = poll(err("slow_down"), now=(30 + i) * S)
        ck("F4 slow_down is capped at 60", r[3] == 60)
        showing()
        r = poll("", now=6 * S, st=429, ra=0)
        ck("F4 a 429 adds 5 s and waits the interval", r[0] == GO_WAIT and r[3] == 10 and r[4] == 16 * S)
        r = poll("", now=16 * S, st=429, ra=40)
        ck("F4 a 429's Retry-After is waited", r[0] == GO_WAIT and r[4] == 56 * S)
        r = poll("", now=56 * S, st=429, ra=3600)
        ck("F4 a 429's Retry-After is capped at 60", r[0] == GO_WAIT and r[4] == 116 * S)
        showing()
        r = poll("", now=6 * S, st=500)
        ck("F4 a 5xx doubles the wait and counts", r[0] == GO_WAIT and r[4] == 16 * S and r[5] == 1)
        r = poll("", now=16 * S, st=503)
        ck("F4 a second 5xx counts", r[0] == GO_WAIT and r[5] == 2)
        r = poll("", now=26 * S, st=502)
        ck("F4 a third 5xx in a row ends server", r[0] == GO_END and r[1] == "server" and r[2] == IDLE)
        showing()
        poll("", now=6 * S, tr=T_LOST, st=0)
        r = poll(err("authorization_pending"), now=16 * S)
        ck("F4 an answered poll resets the failure run", r[5] == 0)
        poll("", now=21 * S, tr=T_CONNECT, st=0)
        poll("", now=31 * S, tr=T_LOST, st=0)
        r = poll("", now=41 * S, tr=T_NOMEM, st=0)
        ck("F4 three transport failures in a row end the link", r[0] == GO_END and r[1] == "orb-error")
        showing()
        poll("", now=6 * S, tr=T_LOST, st=0)
        poll("", now=16 * S, tr=T_LOST, st=0)
        r = poll("", now=26 * S, tr=T_LOST, st=0)
        ck("A14.4 three polls the site never answered end site-silent", r[0] == GO_END and r[1] == "site-silent")
        showing()
        poll("", now=6 * S, tr=T_CONNECT, st=0)
        poll("", now=16 * S, tr=T_CONNECT, st=0)
        r = poll("", now=26 * S, tr=T_CONNECT, st=0)
        ck("A14.4 three polls with no route (or no lease) end no-internet", r[0] == GO_END and r[1] == "no-internet")
        showing()
        r = poll("", now=6 * S, tr=T_CONNECT, st=0)
        ck("F4 a transport failure ends nothing alone", r[0] == GO_WAIT)
        showing(interval=60)
        r = poll("", now=61 * S, st=500)
        ck("F4 the doubled wait is capped at 60", r[4] == 121 * S)
        showing()
        r = poll("", now=6 * S, tr=T_TLS, st=0)
        ck("F4 a TLS failure ends tls at once", r[0] == GO_END and r[1] == "tls")
        for w, want in (("access_denied", "declined"), ("expired_token", "expired"), ("invalid_grant", "expired"),
                        ("bad_request", "refused"), ("", "refused")):
            showing()
            r = poll(err(w) if w else "{}", now=6 * S)
            ck("F4 400 %s ends %s" % (w or "(no word)", want), r[0] == GO_END and r[1] == want and r[2] == IDLE)
        for st, want in ((413, "refused"), (415, "refused"), (404, "server"), (401, "server"), (302, "redirect"),
                         (410, "server"), (403, "server")):
            showing()
            r = poll("", now=6 * S, st=st)
            ck("F4 %d ends %s" % (st, want), r[0] == GO_END and r[1] == want)
        showing()
        ck("F4 an ended link holds no code", poll(err("access_denied"), now=6 * S) and c.op("V").split()[2:4] == ["-", "-"])

        # the approved answer
        def approved(body, over=0):
            showing()
            return poll(body, now=6 * S, st=200, over=over)

        r = approved('{"code":"%s","account":"@greg"}' % CODE)
        v = c.op("V").split()
        ck("F4 an approved answer asks", r[0] == GO_ASK and r[2] == ASKING and unhx(v[5]) == CODE and unhx(v[6]) == "@greg")
        r = approved('{"code":"%s","account":null}' % CODE)
        ck("F4 an account with no handle asks too", r[0] == GO_ASK and c.op("V").split()[6] == "-")
        r = approved('{"code":"%s"}' % CODE)
        ck("F4 an absent account asks too", r[0] == GO_ASK)
        r = approved('{"x":[{"y":1}],"code":"%s","account":"@greg","expiresIn":600}' % CODE)
        ck("F4 unknown keys in the approval are ignored", r[0] == GO_ASK)
        for name, body in {
            "no code": '{"account":"@greg"}',
            "a code of 31": '{"code":"%s"}' % CODE[:31],
            "an uppercase code": '{"code":"%s"}' % CODE.upper(),
            "a second code": '{"code":"%s","code":"%s"}' % (CODE, "f" * 32),
            "a second account": '{"code":"%s","account":"@greg","account":"@eve"}' % CODE,
            "an account with no @": '{"code":"%s","account":"greg"}' % CODE,
            "an account of 26": '{"code":"%s","account":"@%s"}' % (CODE, "a" * 25),
            "an account of 3": '{"code":"%s","account":"@ab"}' % CODE,
            "an account with a space": '{"code":"%s","account":"@gr eg"}' % CODE,
            "an account with uppercase": '{"code":"%s","account":"@Greg"}' % CODE,
            "an account starting with a digit": '{"code":"%s","account":"@1greg"}' % CODE,
            "an account that is a number": '{"code":"%s","account":7}' % CODE,
            "trailing bytes": '{"code":"%s"} x' % CODE,
            "an array": '[{"code":"%s"}]' % CODE,
            "a NUL escape": '{"code":"%s","account":"@greg\\u0000"}' % CODE,
        }.items():
            r = approved(body)
            ck("F4 an approval with %s is a broken answer" % name, r[0] == GO_END and r[1] == "server")
            ck("F4 an approval with %s keeps no code" % name, c.op("V").split()[5] == "-")
        r = approved('{"code":"%s"}' % CODE, over=1)
        ck("F4 an approval over 1 KiB is a broken answer", r[0] == GO_END and r[1] == "server")
        r = approved('{"code":"%s","account":"@%s"}' % (CODE, "a" + "b" * 23))
        ck("F4 an account of 25 is fine", r[0] == GO_ASK)
        c.op("I")
        r = poll(err("authorization_pending"), now=6 * S)
        ck("F4 a poll answered after a stop is not acted on", r[0] == GO_END and r[2] == IDLE)

        # ---- F6: the card ----
        approved('{"code":"%s","account":"@greg"}' % CODE)
        ck("F6 a turn refuses and wipes the code", c.op("A 0") == "ANS 0 0 -")
        approved('{"code":"%s","account":"@greg"}' % CODE)
        ck("F6 a press claims", c.op("A 1") == "ANS 1 4 " + hx(CODE))
        ck("F6 a second press changes nothing", c.op("A 1").startswith("ANS 0 4"))
        ck("F6 CLAIMING is not cancelled (O1's call runs to its end)", c.op("C") == "CANCEL 0 4")
        showing()
        ck("F6 a press with nothing asked does nothing", c.op("A 1").startswith("ANS 0 2"))
        approved('{"code":"%s","account":"@greg"}' % CODE)
        ck("F6 a stop while the card is up wipes it", c.op("C") == "CANCEL 1 0" and c.op("V").split()[5] == "-")

        # ---- F7: the hand-over to O1's claim machine ----
        c.op("I")
        r = c.op("TK 7 0 %s %s" % (hx(CODE), hx(ORIGIN))).split()
        ck("F7 take: IDLE -> CALLING with the code and origin", r[1:5] == ["1", "2", hx(CODE), hx(ORIGIN)] and r[5] == "7")
        ck("F7 take while CALLING is refused", c.op("TK 8 0 %s %s" % (hx("f" * 32), hx(ORIGIN))).split()[1:3] == ["0", "2"])
        c.op("I")
        ck("F7 take with a bad code is refused", c.op("TK 1 0 %s %s" % (hx(CODE.upper()), hx(ORIGIN))).split()[1:3] == ["0", "0"])
        ck("F7 take with a short code is refused", c.op("TK 1 0 %s %s" % (hx(CODE[:31]), hx(ORIGIN))).split()[1:3] == ["0", "0"])
        ck("F7 take with an http origin is refused", c.op("TK 1 0 %s %s" % (hx(CODE), hx("http://a.b"))).split()[1:3] == ["0", "0"])
        ck("F7 take with a path is refused", c.op("TK 1 0 %s %s" % (hx(CODE), hx(ORIGIN + "/x"))).split()[1:3] == ["0", "0"])
        ck("F7 take with http in a dev build", c.op("TK 1 1 %s %s" % (hx(CODE), hx("http://a.b:3000"))).split()[1:3] == ["1", "2"])
        c.op("I")
        ck("F7 the origin is stored lowercase", c.op("TK 1 0 %s %s" % (hx(CODE), hx("https://TheOrb.Studio"))).split()[4] == hx(ORIGIN))
        c.op("I")
        c.op("TH %s %s" % (CODE, hx(ORIGIN)))
        ck("F7 take while a cable code is HELD is refused", c.op("TK 1 0 %s %s" % (hx(CODE), hx(ORIGIN))).split()[1:3] == ["0", "1"])

        # ---- bodies ----
        r = c.op("SB 256 %s %s" % (hx("Kitchen"), hx("v1.9.0+1a2b3c4"))).split()
        ck("the start body is exactly the four keys",
           unhx(r[2]) == '{"hardwareId":"aa:bb:cc:dd:ee:ff","board":"esp32s3","firmware":"v1.9.0+1a2b3c4","name":"Kitchen"}')
        r = c.op("SB 256 %s %s" % (hx('Ki"t\\n'), hx("v1.9.0"))).split()
        ck("the name is JSON-escaped", '"name":"Ki\\"t\\\\n"' in unhx(r[2]))
        r = c.op("SB 256 %s %s" % (hx("Ki\x01t"), hx("v1.9.0"))).split()
        ck("a name with a control byte goes as empty", '"name":""' in unhx(r[2]))
        r = c.op("SB 256 %s %s" % (hx("K\xc3\xa9"), hx("v1.9.0"))).split()
        ck("a name with a non-ASCII byte goes as empty", '"name":""' in unhx(r[2]))
        r = c.op("SB 256 %s %s" % (hx("n" * 33), hx("v1.9.0"))).split()
        ck("a name over 32 goes as empty", '"name":""' in unhx(r[2]))
        r = c.op("SB 256 %s %s" % (hx("n" * 32), hx("v1.9.0"))).split()
        ck("a name of 32 goes whole", '"name":"%s"' % ("n" * 32) in unhx(r[2]))
        ck("the start body refuses a small buffer", c.op("SB 40 %s %s" % (hx("Kitchen"), hx("v1.9.0"))).split()[1] == "-1")
        showing()
        r = c.op("PB").split()
        ck("the poll body is the device code and the hardware id",
           unhx(r[2]) == '{"deviceCode":"%s","hardwareId":"aa:bb:cc:dd:ee:ff"}' % DEVICE)
        c.op("I")
        ck("no poll body without a device code", c.op("PB").split()[1] == "-1")

        # ---- F9: the glass ----
        showing()
        q = c.op("Q").split()
        ck("F9 the QR is the address and the code", unhx(q[1]) == URI + "?c=" + USER)
        ck("F9 the address to type has no scheme", unhx(q[2]) == "theorb.studio/link")
        fresh()
        ck("F9 no QR before the code", c.op("Q") == "QR - -")
        longest = "https://" + "a" * 52 + ".st/link"
        showing(verificationUri=longest)
        ql = unhx(c.op("Q").split()[1])
        ck("F9 the longest link fits a version-5 code at ECC M (84 bytes)", len(ql) == 80 and len(ql) <= 84)
        ck("tail is the MAC's last two bytes", c.op("TL") == "TAIL ee:ff")

        # ---- grammar ----
        ck("user: the 20 consonants", c.op("G u %s" % hx("ZXWV-TSRQ")) == "OK 1")
        for bad_u in ("BCDF-GHJ", "BCDFGHJKL", "BCDF GHJK", "AEIO-UBCD", "bcdf-ghjk", "BCDF-GHJK ", ""):
            ck("user: %r refused" % bad_u, c.op("G u %s" % hx(bad_u)) == "OK 0")
        ck("account: a handle of 24", c.op("G a %s" % hx("@a" + "b" * 23)) == "OK 1")
        for bad_a in ("@", "@ab", "greg", "@greg!", "@_greg", "@greg.x", "@" + "a" * 25):
            ck("account: %r refused" % bad_a, c.op("G a %s" % hx(bad_a)) == "OK 0")
        ck("uri: a port", c.op("G r %s" % hx("https://a.b:8443/link")) == "OK 1")
        for bad_r in ("https://a.b/link/", "https://a.b/Link", "https://a.b:0/link", "https://a..b/link",
                      "https:///link", "https://a.b", "/link", "ftp://a.b/link"):
            ck("uri: %r refused" % bad_r, c.op("G r %s" % hx(bad_r)) == "OK 0")
        ck("uri: http refused in a release", c.op("G r %s" % hx("http://a.b/link")) == "OK 0")
        ck("uri: http in a dev build", c.op("G R %s" % hx("http://a.b/link")) == "OK 1")
        ck("device: 43 of base64url", c.op("G d %s" % hx(DEVICE)) == "OK 1")
        ck("device: 43 with '=' refused", c.op("G d %s" % hx("=" + DEVICE[1:])) == "OK 0")

        # ---- SM: the site move. The same machine, walked with no hand; the card stays shut.
        B_EX = "https://b.example"

        def mb(origin, now=0):
            return c.op("MB %d %s" % (now, hx(origin)))

        def jbody(line):                       # "CBODY <n> <hex|->" / "DBODY ..." -> text or None
            t = line.split()
            return None if t[2] == "-" else unhx(t[2])

        c.op("I")
        ck("SM the move is begun from idle", mb(B_EX) == "MOVBEGIN 1 1 %s 1" % hx(B_EX))
        ck("SM a second begin while one runs is refused", mb("https://c.example") == "MOVBEGIN 0 1 %s 1" % hx(B_EX))
        for bad_o in ("http://b.example", "https://b.example.", "https://user@b.example",
                      "https://b.example/x", "b.example", "https://-b.example", "https://b.example:0",
                      "https://b.example:8443/", "ftp://b.example", "", "https://" + "a" * 56):
            c.op("I")
            ck("SM target %r refused" % bad_o, mb(bad_o) == "MOVBEGIN 0 0 - 0")
        for good_o in ("https://b.example", "https://b.example:8443", "https://" + "a" * 55, "https://a-b.example"):
            c.op("I")
            ck("SM target %r accepted" % good_o, mb(good_o) == "MOVBEGIN 1 1 %s 1" % hx(good_o))
        c.op("I")
        c.op("B 0")
        ck("SM a move is refused mid-press", mb(B_EX) == "MOVBEGIN 0 1 - 0")
        showing()
        ck("SM a move is refused while a code shows", mb(B_EX) == "MOVBEGIN 0 2 - 0")
        c.op("I")
        mb(B_EX)
        ck("SM a cancelled move is gone", c.op("C") == "CANCEL 1 0" and
           c.op("MH 256 %s" % hx("Moving to %s")) == "HDR 0 -" and c.op("DB -") == "DBODY 0 -")

        # the move's walk: start at B, the code to A, the poll, the claim — no card in sight
        c.op("I")
        mb(B_EX)
        ck("SM the header names B's host while the code is live",
           c.op("MH 256 %s" % hx("Moving to %s")) == "HDR 1 %s" % hx("Moving to b.example"))
        ck("SM no code body before the start's answer", c.op("CB %d" % (31 * S)) == "CBODY -1 -")
        ck("SM the move's start is judged as the press's is", start(start_ok(), now=1 * S) == "START - 0 2")
        ck("SM the header still names B once the code shows",
           c.op("MH 256 %s" % hx("Moving to %s")) == "HDR 1 %s" % hx("Moving to b.example"))
        ck("SM the code body is the user code and its life",
           jbody(c.op("CB %d" % (31 * S))) == '{"userCode":"BCDF-GHJK","expiresIn":569}')
        ck("SM the code body runs out with the code", jbody(c.op("CB %d" % (601 * S))) is None)
        showing()
        ck("SM a pressed link has no code body", jbody(c.op("CB %d" % (31 * S))) is None)

        # A's move/code answer, judged like the start's
        c.op("I")
        mb(B_EX)
        ck("SM the report waits out of thin air", c.op("MR %d 0 0" % T_CONNECT) == "MREP - 3000")
        ck("SM the report is tried once", c.op("MR %d 0 0" % T_CONNECT) == "MREP no-internet 0")
        c.op("I"); mb(B_EX)
        ck("SM a 429 on the report is tried once after Retry-After",
           c.op("MR 0 429 7") == "MREP - 7000" and c.op("MR 0 429 7") == "MREP busy 0")
        c.op("I"); mb(B_EX)
        ck("SM the report's 429 budget is its own after a retried start",
           (start(start_ok(), now=1 * S, st=429, ra=7) == "START - 7000 1" and
            start(start_ok(), now=9 * S) == "START - 0 2" and c.op("MR 0 429 3") == "MREP - 3000"))
        c.op("I"); mb(B_EX)
        ck("SM a lost report is never re-sent blind (BF §14: site-silent)", c.op("MR %d 0 0" % T_LOST) == "MREP site-silent 0")
        ck("SM a TLS report fails clean", c.op("MR %d 0 0" % T_TLS) == "MREP tls 0")
        ck("SM a 429 without a wait hint waits the default", c.op("MR 0 429 0") == "MREP - 5000")
        ck("SM a 204 on the report is the answer", c.op("MR 0 204 0") == "MREP - 0")
        ck("SM a 401 on the report ends it (A's token was A's)", c.op("MR 0 401 0") == "MREP server 0")
        ck("SM a 400 on the report is a refusal", c.op("MR 0 400 0") == "MREP refused 0")

        # the approved answer claims without asking
        c.op("I")
        mb(B_EX)
        start(start_ok(), now=1 * S)
        r = poll('{"code":"%s","account":"@greg"}' % CODE, now=6 * S, st=200)
        ck("SM an approved answer goes to the claim with no card", r[0] == GO_MOVE and r[2] == CLAIMING)
        ck("SM the approval's code is held for the claim", unhx(c.op("V").split()[5]) == CODE)
        ck("SM the header rests once the claim has the code", c.op("MH 256 %s" % hx("Moving to %s")) == "HDR 0 -")
        ck("SM no code body once B approved", jbody(c.op("CB %d" % (31 * S))) is None)
        ck("SM the done body names where the orb went", jbody(c.op("DB -")) == '{"origin":"https://b.example"}')
        ck("SM a failed verdict beats the happy shape", jbody(c.op("DB %s" % hx("declined"))) == '{"failed":"declined"}')
        ck("SM the done body escapes a word's quotes",
           jbody(c.op("DB %s" % hx('a"b\\'))) == '{"failed":"a\\"b\\\\"}')
        ck("SM a long failed word is refused", jbody(c.op("DB %s" % hx("x" * 32))) is None)
        c.op("I")
        ck("SM no done body while no move is alive", c.op("DB %s" % hx("declined")) == "DBODY 0 -")

        # ---- BF §16: a failed move is told to A, whatever ended it ----
        A_EX = "https://test.theorb.studio"
        for name, kw, want in [("302 (a login proxy)", dict(st=302), "redirect"), ("301", dict(st=301), "redirect"),
                               ("307", dict(st=307), "redirect"), ("401", dict(st=401), "server"),
                               ("an HTML 200", dict(st=200), "server"), ("a TLS failure", dict(tr=T_TLS, st=0), "tls"),
                               ("a 1 MB body (the read cap)", dict(st=200, over=1), "server"),
                               ("no answer", dict(tr=T_LOST, st=0), "site-silent")]:
            c.op("I")
            mb(B_EX)
            body = "<html>sign in</html>" if kw.get("st") == 200 else ""
            r = start(body, **kw)
            ck("A16.1 the far site's %s ends the start with %s" % (name, want), r.startswith("START %s 0 " % want))
            ck("A16.1 %s: the state machine is wiped (the bug: no body from it)" % name, c.op("DB %s" % hx(want)) == "DBODY 0 -")
            ck("A16.1 %s: the road's own copy still makes the body, once" % name,
               jbody(c.op("DT %s %s" % (hx(B_EX), hx(want)))) == '{"failed":"%s"}' % want)
        c.op("I")
        mb(B_EX)
        start("", tr=T_CONNECT, st=0)
        ck("A16.1 no DNS or no route: no-internet, after the one retry", start("", tr=T_CONNECT, st=0, now=5 * S).startswith("START no-internet"))
        showing()
        r = poll("", now=6 * S, st=302)
        ck("A16.2 a poll's 3xx ends redirect", r[0] == GO_END and r[1] == "redirect")
        ck("BF16 the copy's body needs a site B", c.op("DT - %s" % hx("redirect")) == "DBODY 0 -")
        ck("BF16 the copy's happy body names B", jbody(c.op("DT %s -" % hx(B_EX))) == '{"origin":"%s"}' % B_EX)
        ck("BF16 the copy's body refuses a B off the grammar", c.op("DT %s -" % hx("http://b.example")) == "DBODY 0 -")
        # the owed report: three posts at most, a 2xx closes it
        ck("A16.4 a failed move's report is owed", c.op("RB %s %s %s" % (hx(A_EX), hx(B_EX), hx("redirect"))) == "RBEGIN 1 1 0")
        r = c.op("RS %d 0" % T_CONNECT)
        ck("A16.4 a post A did not hear stays owed, with its body", r.startswith("RSENT 1 1 ") and unhx(r.split()[3]) == '{"failed":"redirect"}')
        ck("A16.4 a 500 is not heard either", c.op("RS 0 500").startswith("RSENT 1 2 "))
        ck("A16.4 the third post is the last, heard or not", c.op("RS 0 502") == "RSENT 0 0 -")
        c.op("RB %s %s %s" % (hx(A_EX), hx(B_EX), hx("tls")))
        ck("A16.4 a 2xx closes it at once", c.op("RS 0 200") == "RSENT 0 0 -")
        c.op("RB %s %s %s" % (hx(A_EX), hx(B_EX), hx("tls")))
        ck("A16.4 a 204 is heard too", c.op("RS 0 204") == "RSENT 0 0 -")
        c.op("RB %s %s %s" % (hx(A_EX), hx(B_EX), hx("tls")))
        ck("A16.4 a 302 from A is not heard", c.op("RS 0 302").startswith("RSENT 1 1 "))
        for name, fr, to, w in [("an A off the grammar", "http://a.example", B_EX, "tls"), ("a B off the grammar", A_EX, "ftp://b", "tls"),
                                ("an empty word", A_EX, B_EX, ""), ("a word too long", A_EX, B_EX, "x" * 32),
                                ("a control character", A_EX, B_EX, "a\x01b")]:
            ck("A16.4 nothing is owed for %s" % name, c.op("RB %s %s %s" % (hx(fr), hx(to), hx(w) if w else "-")) == "RBEGIN 0 0 0")
        ck("A16.4 a refused begin leaves nothing to send", c.op("RS 0 500") == "RSENT 0 0 -")

        # the pace is the press's pace on the move's road too
        c.op("I")
        mb(B_EX)
        start(start_ok(), now=1 * S)
        ck("SM the deadline expires like a pressed link's", poll("", now=601 * S, st=200)[1] == "expired")
        c.op("I")
        mb(B_EX)
        start(start_ok(), now=1 * S)
        poll(err("authorization_pending"), now=6 * S)
        r = poll(err("slow_down"), now=11 * S)
        ck("SM slow_down paces like the press's road", r[0] == GO_WAIT and r[3] == 10 and r[4] == 21 * S)

        # ---- F11: the cards' words, longest values (the words file is read by lint_checks) ----
        c.op("I")
    finally:
        c.close()
    return fails


def card_checks(exe, words):
    """F11: each card body, filled with the longest account and host, within K1's 160."""
    fails = []
    c = Link(exe)
    try:
        acct = "@a" + "b" * 23                                  # 25
        host = "https://" + "a" * 52 + ".st:8443"               # 63-byte origin
        for key in ("ORB_LINK_W_ASK_BODY", "ORB_LINK_W_TAKEOVER_BODY"):
            fmt = words.get(key)
            if fmt is None:
                fails.append("F11 %s is in the words file" % key)
                continue
            for a in (acct, ""):
                r = c.op("K 161 %s %s %s %s" % (hx(fmt), hx(a), hx(words.get("ORB_LINK_W_NOHANDLE", "")), hx(host))).split()
                if int(r[1]) <= 0 or int(r[1]) > 160:
                    fails.append("F11 %s fits 160 for %s" % (key, "the longest handle" if a else "no handle"))
                elif not re.fullmatch(r"[ -~]+", unhx(r[2])):
                    fails.append("F11 %s is printable ASCII" % key)
            r = c.op("K 161 %s %s %s %s" % (hx(fmt), hx("@greg"), hx("x"), hx("https://theorb.studio"))).split()
            if "@greg" not in unhx(r[2]) or ("{h}" in fmt and "theorb.studio" not in unhx(r[2])) or "{" in unhx(r[2]):
                fails.append("F11 %s fills its {a} and {h}" % key)
        r = c.op("K 10 %s %s %s %s" % (hx("{a} and more"), hx(acct), hx("x"), hx("https://a.b"))).split()
        if r[1] != "-1":
            fails.append("F11 a card past its buffer is refused, not cut")
        r = c.op("K 64 %s %s %s %s" % (hx("%s %n {a}"), hx("@greg"), hx("x"), hx("https://a.b"))).split()
        if unhx(r[2]) != "%s %n @greg":
            fails.append("F11 the format is never a printf format")
        title = words.get("ORB_LINK_W_ASK_TITLE", "")
        if not (0 < len(title) <= 15 and re.fullmatch(r"[ -~]+", title)):
            fails.append("F11 the link card's title is within 15 ASCII")
    finally:
        c.close()
    return fails


# ---- lints over the glue --------------------------------------------------------------------

SOURCES = [
    "main/net/orb_claim.c", "main/net/orb_claim_words.h", "main/net/orb_net.c", "main/menu/menu_view.c",
    "main/Kconfig", "sdkconfig.defaults", "main/CMakeLists.txt",
]


def read(*p):
    with open(os.path.join(ROOT, *p)) as f:
        return f.read()


def code_only(src):
    src = re.sub(r"/\*[\s\S]*?\*/", "", src)
    return re.sub(r"//[^\n]*", "", src)


def words_of(text):
    """The words file's #defines, string pieces joined."""
    out = {}
    for m in re.finditer(r"#define (ORB_\w+)[ \t]*\\?\s*((?:\"(?:[^\"\\]|\\.)*\"[ \t]*\\?\s*)+)", text):
        out[m.group(1)] = "".join(re.findall(r"\"((?:[^\"\\]|\\.)*)\"", m.group(2)))
    return out


def fn_body(src, name):
    """The body of the function `name` defined in src (braces matched), or ""."""
    m = re.search(r"\n[^\n;(]*\b%s\([^;{)]*\)\s*\{" % re.escape(name), src)
    if not m:
        return ""
    i, depth = m.end(), 1
    while i < len(src) and depth:
        depth += {"{": 1, "}": -1}.get(src[i], 0)
        i += 1
    return src[m.end():i - 1]


def all_c_files():
    out = {}
    for d, _, fs in os.walk(os.path.join(ROOT, "main")):
        for f in fs:
            if f.endswith((".c", ".h")):
                p = os.path.join(d, f)
                out[os.path.relpath(p, ROOT)] = open(p, errors="replace").read()
    return out


def lint_checks(files, cfiles):
    """files: {relpath: text}. Returns the failed lint names."""
    fails = []

    def ck(name, ok):
        if not ok:
            fails.append(name)

    glue_raw = files["main/net/orb_claim.c"]
    glue = code_only(glue_raw)
    net = code_only(files["main/net/orb_net.c"])
    menu = code_only(files["main/menu/menu_view.c"])
    kcfg = files["main/Kconfig"]
    words = words_of(files["main/net/orb_claim_words.h"])

    # F1: only a hand starts a link; any press stops one.
    act = fn_body(menu, "act_link")
    ck("F1 the page's press passes the physical latch", "orb_claim_link_press(input_router_press_physical())" in act)
    press = fn_body(glue, "orb_claim_link_press")
    ck("F1 a link begins only on a physical press", re.search(r"else if \(physical\) \{[^}]*orb_link_core_begin", press) is not None)
    ck("F1 any press stops a running link",
       re.search(r"if \(s_lk\.state != ORB_LINK_IDLE\) \{\s*stopped = orb_link_core_cancel", press) is not None)
    ck("F1 nothing else begins a link", glue.count("orb_link_core_begin(") == 1)

    # F2: the codes never reach a log, a print or a LAN answer.
    logs = re.findall(r"\b(?:ESP_LOG[EWIDV]|printf|puts|fprintf)\s*\(([^;]*)\);", glue)
    ck("F2 the lint found the link's log lines", sum("link" in a for a in logs) >= 5)
    ck("F2 no log names the user code", not any(re.search(r"\.user\b|\buser\b", a) for a in logs))
    ck("F2 no log names the device code", not any(re.search(r"\.device\b|device", a) for a in logs))
    ck("F2 no log names the setup code", not any(re.search(r"\.code\b|s_held|s_link_body|s_resp\b", a) for a in logs))
    handlers = re.findall(r"static esp_err_t (h_[a-z0-9_]+)\(httpd_req_t \*req\)\n\{([\s\S]*?)\n\}", net)
    ck("F2 the lint found the LAN handlers", len(handlers) > 20)
    ck("F2 no LAN handler reaches the link", not any("orb_claim_link" in b or "orb_link_" in b for _, b in handlers))
    ck("F2 the device code never leaves the core but in the poll body",
       re.search(r"s_lk\.device", glue) is None)

    # F8: the default site is a Kconfig string; no C file names a host.
    m = re.search(r"config ORB_LINK_DEFAULT_ORIGIN\n([\s\S]*?)(?:\n\s*config |\nendmenu)", kcfg)
    ck("F8 ORB_LINK_DEFAULT_ORIGIN is a Kconfig string", bool(m) and re.search(r"^\s*string ", m.group(1), re.M) is not None)
    ck("F8 it defaults to https://theorb.studio",
       bool(m) and re.search(r'^\s*default "https://theorb\.studio"\s*$', m.group(1), re.M) is not None)
    ck("F8 no C file names theorb.studio",
       not any("theorb.studio" in lit for t in cfiles.values()
               for lit in re.findall(r"\"((?:[^\"\\\n]|\\.)*)\"", re.sub(r"/\*[\s\S]*?\*/", "", t))))
    ck("F8 the glue reads the default from Kconfig", "#define LINK_DEFAULT_ORIGIN CONFIG_ORB_LINK_DEFAULT_ORIGIN" in glue_raw)
    lo = fn_body(glue, "link_origin")
    ck("F8/A14.1 the stored origin comes first, then the home, then the build's default",
       "orb_claim_core_link_origin(s_linked_origin, s_home, LINK_DEFAULT_ORIGIN, CLAIM_ALLOW_HTTP)" in lo)
    ck("F8 the origin passes O1's grammar before anything is called", "if (o) snprintf(out, cap" in lo and "return o != NULL;" in lo)
    ck("A14.4 a poll with no lease is no-internet (nothing was sent), never site-silent",
       "int tr = ORB_LINK_T_CONNECT, status = 0;" in fn_body(glue, "link_run") and
       "int tr = ORB_LINK_T_CONNECT, status = 0;" in fn_body(glue, "move_run") and "int tr = ORB_LINK_T_LOST" not in glue)
    ck("A16.2 the client never follows a redirect (no esp_http_client_perform, whose redirect handling would)",
       "esp_http_client_perform" not in code_only(read("main/net/orb_https.c")))
    ck("A14.4 site-silent says the glass's own can't-reach words",
       'if (!strcmp(w, "site-silent"))   return ORB_LINK_W_R_NO_INTERNET;' in glue)
    run = fn_body(glue, "link_run")
    i_origin = run.find("link_origin(s_origin")
    i_call = run.find("attempt(")
    ck("F8 nothing is called without an origin", 0 <= i_origin < i_call)
    ck("F8 nothing is called without a lease", 0 <= run.find("s_hooks.leased()") < i_call)

    # F6/F10: the card names the account; the claim is taken only on its yes.
    ck("F6 the link card is K1's card with the words file's title",
       "orb_confirm_ask(ORB_LINK_W_ASK_TITLE, s_card, ORB_CONFIRM_WAIT_MS)" in run)
    ck("F6 the card's body is the words file's, filled by the core",
       "orb_link_core_card(s_card, sizeof s_card, ORB_LINK_W_ASK_BODY" in run)
    ck("F6 only a YES answers the card", "orb_link_core_answered(&s_lk, a == ORB_CONFIRM_YES)" in run)
    ck("F6 the claim is taken only after the yes", "yes && orb_claim_core_take(&s_sm, s_lk.code, s_origin" in run)
    ck("F6 the claim runs only when taken", re.search(r"if \(!took\) \{[^}]*return; \}\s*[\s\S]*run_call\(\);", run) is not None)
    ck("F6 the setup code is wiped from the link once handed over", "wipe(s_lk.code, sizeof s_lk.code);" in run)
    tk = fn_body(glue, "takeover")
    ck("F10 O4's card names the account on this road",
       re.search(r"if \(s_link_via &&\s*orb_link_core_card\(s_card, sizeof s_card, ORB_LINK_W_TAKEOVER_BODY", tk) is not None)
    ck("F10 O4's ask still decides", "orb_claim_core_ask(&s_sm, s_linked_origin, now_us())" in tk)
    ck("F10 the road is marked only around the claim", re.search(r"s_link_via = true;\s*run_call\(\);\s*s_link_via = false;", run) is not None)

    # The pace and the glass hold.
    ck("the poll keeps the carousel and the idle app off the code", "input_router_page_activity(NULL, false);" in run)
    ck("a stop is honoured after every call", run.count("if (!live) return;") >= 2)

    # §5: the page.
    ck("§5 the page is in the table with its leave", re.search(r"\[PG_LINK\]\s*=\s*\{[^}]*\.leave = leave_link", menu) is not None)
    ck("§5 the page's leave stops the link", "orb_claim_link_leave()" in fn_body(menu, "leave_link"))
    ck("§5 the menu put away stops the link", "if (!armed) orb_claim_link_leave();" in menu)
    ck("§5 the QR holds the longest link (version 5)", re.search(r"#define QR_VER_MAX 5\b", menu) is not None)
    ck("§5 the QR's text buffer holds the longest link", "static char s_qr_url[ORB_LINK_QR_MAX + 1];" in menu)
    ck("§5 the QR rests after two minutes", "#define LINK_QR_REST_US (120LL * 1000000)" in menu and
       "esp_timer_get_time() < s_link_qr_until" in fn_body(menu, "link_qr_on"))
    # v1.9.16 (owner 2026-12-01): no top row opens the page; the carousel's Link card does.
    ck("§5 the page's title is the words file's", "return ORB_LINK_W_PAGE;" in fn_body(menu, "title_link"))
    ck("§5 the carousel opens the page", "s_pg = P(PG_LINK);" in fn_body(menu, "menu_view_open_link"))
    ck("the build compiles the core", '"net/orb_link_core.c"' in files["main/CMakeLists.txt"])

    # ---- SM: the site move's glue (docs/specs/sm-site-move-firmware.md) ----
    mrun = fn_body(glue, "move_run")
    mend = fn_body(glue, "move_end")
    mab = fn_body(glue, "move_abandon")
    mlink = fn_body(glue, "orb_claim_link_move")
    ck("SM the moved link runs the move road", "if (moved) { move_run(); return; }" in run and "static void move_run(void)" in glue)
    ck("SM the move answers drive the same machine",
       "orb_link_core_polled(&s_lk, tr, status, s_resp" in mrun and "orb_link_core_started(&s_lk, tr, status, s_resp" in mrun)
    ck("SM the move never opens a card", "ORB_LINK_GO_ASK" not in mrun and "orb_confirm_ask" not in mrun and
       "ORB_LINK_GO_MOVE" in mrun)
    ck("SM the code is with A before the first poll", -1 < mrun.find("MOVE_CODE_PATH") < mrun.find("LINK_POLL_PATH"))
    ck("SM the reports carry A's token and go to A alone",
       re.search(r'attempt\("move code", from, MOVE_CODE_PATH, s_link_body, clen, s_bearer', mrun) is not None and
       re.search(r'attempt\("move done", from, MOVE_DONE_PATH, s_link_body, n, s_bearer', mend) is not None)
    ck("SM B never sees the token",
       re.search(r'attempt\("link call", to, LINK_START_PATH, s_link_body, blen, NULL', mrun) is not None and
       re.search(r'attempt\("link poll", to, LINK_POLL_PATH, s_link_body, plen, NULL', mrun) is not None)
    ck("SM the claim at B is https, whatever this build's dev site is",
       re.search(r"orb_claim_core_take\(&s_sm, s_lk\.code, to, false, now_us\(\)\)", mrun) is not None)
    ck("SM the token leaves RAM with the report, in that order",
       -1 < mend.find('attempt("move done"') < mend.find("wipe(s_bearer"))
    ck("SM a stopped move says nothing and keeps no token",
       "wipe(s_bearer" in mab and "MOVE_DONE" not in mab and "attempt" not in mab)
    ck("SM the move's origin comes home before the link ends",
       -1 < mend.find("snprintf(s_origin, sizeof s_origin") < mend.find("link_end(word)"))
    ck("SM only A's own record wakes a move",
       "s_linked_origin[0]" in mlink and 'strcmp(origin, s_linked_origin) != 0' in mlink)
    ck("SM a move is only begun from rest",
       "s_lk.state == ORB_LINK_IDLE && s_sm.state == ORB_CLAIM_IDLE" in mlink and
       "orb_link_core_move_begin(&s_lk, origin" in mlink)
    ck("SM the takeover card is barred on the move's road", "if (s_move_via) return word;" in fn_body(glue, "takeover"))
    ck("SM a turn-away is told to the site, once and tokenless",
       re.search(r'if \(a == ORB_CONFIRM_NO\)[\s\S]{0,500}attempt\("link decline", s_origin, LINK_DECLINE_PATH, dbody, dlen, NULL', run) is not None and
       run.count("LINK_DECLINE_PATH") == 1)
    ck("SM the turn-away's body is the poll's", "orb_link_core_poll_body(&s_lk, dbody" in run)
    ck("SM every call names its road's origin",
       re.search(r"static void attempt\(const char \*what, const char \*origin", glue) is not None)
    ck("SM the page's header while moving is the core's and the words'",
       "orb_claim_link_moving(" in menu and "ORB_LINK_W_MOVE_TO" in fn_body(glue, "orb_claim_link_moving"))

    # Every word on the page and in the glue's link answers comes from the words file.
    for fn, src in (("label_link", menu), ("title_link", menu), ("hint_link", menu), ("orb_claim_link_row", glue),
                    ("orb_claim_link_site", glue), ("link_result", glue), ("orb_claim_link_glass", glue),
                    ("orb_claim_link_moving", glue)):
        lits = [l for l in re.findall(r"\"((?:[^\"\\]|\\.)*)\"", fn_body(src, fn)) if l not in ("", "%s", "<- back", "ok") and
                not re.fullmatch(r"[a-z-]+", l)]
        ck("words: %s spells no sentence of its own" % fn, not lits)
    for key in ("ORB_LINK_W_ASK_TITLE", "ORB_LINK_W_ASK_BODY", "ORB_LINK_W_NOHANDLE", "ORB_LINK_W_TAKEOVER_BODY",
                "ORB_LINK_W_PAGE", "ORB_LINK_W_IDLE", "ORB_LINK_W_R_EXPIRED", "ORB_LINK_W_R_NO_WIFI",
                "ORB_LINK_W_MOVE_TO"):
        ck("words: %s is defined" % key, key in words)
    # v192 §6 (ruling 5): a link that ends with studio on opens the full window and says so once,
    # on the glass, from the studio's own hook - the link glue still spells no sentence, and the
    # note holds the store family's 8 s (orb_link_badge_note's own), never the window's 15 minutes.
    studio = code_only(cfiles["main/net/orb_studio.c"])
    ck("v192 §6 the link's done-hook marks the window it opened (claim and handover call it)",
       studio.count("orb_studio_link_changed();") == 1 and
       "s_link_arms = true;" in fn_body(studio, "orb_studio_link_changed"))
    note = re.search(r'orb_link_badge_note\(ORB_STUDIO_LINK_NOTE, (\d+)\);', studio)
    ck("v192 §6 ruling 5: the sentence on the glass is the ruling's, to the letter",
       '#define ORB_STUDIO_LINK_NOTE "Studio Mode is on for 15 minutes; send a design now"' in studio)
    ck("v192 §6 the note is held at most 10 s and the sentence never claims a countdown",
       note is not None and int(note.group(1)) <= 10000 and
       re.search(r"#define ORB_STUDIO_LINK_NOTE \"[^\"]*\"", studio).group(0).count("%") == 0)
    ck("v192 §6 a relink's handover re-opens the session once, on the fresh clock, and paints it",
       studio.count("s_reopen = false") == 1 and
       re.search(r"if \(s_reopen\)[\s\S]{0,120}orb_studio_start\(false\);", studio) is not None)
    ck("v192 §6 the link's own files say nothing about the window: the studio does alone",
       "orb_studio_link_changed" not in menu and "s_link_arms" not in glue and "ORB_STUDIO_LINK_NOTE" not in net)
    return fails


MUTANTS = [
    # the core
    ("an interval of 1 kept", CORE, "    if (s < ORB_LINK_INTERVAL_MIN) return ORB_LINK_INTERVAL_MIN;\n", ""),
    ("slow_down uncapped", CORE, "    if (s > ORB_LINK_INTERVAL_MAX) return ORB_LINK_INTERVAL_MAX;\n", ""),
    ("slow_down ignored", CORE, "            slower(sm);\n            sm->next_us = now_us + (int64_t)sm->interval_s * US;\n            return ORB_LINK_GO_WAIT;",
     "            sm->next_us = now_us + (int64_t)sm->interval_s * US;\n            return ORB_LINK_GO_WAIT;"),
    ("a 429 polls at once", CORE, "        if (wait < sm->interval_s) wait = sm->interval_s;\n", ""),
    ("a 429's wait uncapped", CORE, "        if (wait > ORB_LINK_BUSY_CAP_S) wait = ORB_LINK_BUSY_CAP_S;\n", ""),
    ("failures never end it", CORE, "    if (++sm->fails >= ORB_LINK_FAILS_MAX) { *word = why; return ORB_LINK_GO_END; }",
     "    ++sm->fails;"),
    ("TLS retried in the poll", CORE, '    case ORB_LINK_T_TLS:   *word = "tls"; return ORB_LINK_GO_END;   /* a certificate won\'t heal */',
     "    case ORB_LINK_T_TLS:   return failed(sm, now_us, \"tls\", word);"),
    ("the site's long life kept", CORE, "        if (life > ORB_LINK_LIFE_MAX_S) life = ORB_LINK_LIFE_MAX_S;\n", ""),
    ("the deadline from the answer, not the press", CORE, "sm->until_us = sm->start_us + (int64_t)life * US;",
     "sm->until_us = now_us + (int64_t)life * US;"),
    ("a late answer polled on", CORE, '    if (now_us >= sm->until_us) { *word = "expired"; return ORB_LINK_GO_END; }\n', ""),
    ("denied read as pending", CORE, '        if (!strcmp(w, "access_denied")) { *word = "declined"; return ORB_LINK_GO_END; }\n', ""),
    ("an unknown 400 polled on", CORE, '        *word = "refused";\n        return ORB_LINK_GO_END;\n    }\n    if (status == 429)',
     '        sm->next_us = now_us + (int64_t)sm->interval_s * US;\n        return ORB_LINK_GO_WAIT;\n    }\n    if (status == 429)'),
    ("a second code: the last one wins", CORE, "if (got_code || r != ORB_JSON_STR", "if (r != ORB_JSON_STR"),
    ("a second account: the last one wins", CORE, "            if (got_acct) return false;\n", ""),
    ("the account unchecked", CORE, "if (r != ORB_JSON_STR || t.str_trunc || !orb_link_account_ok(t.str)) return false;",
     "if (r != ORB_JSON_STR || t.str_trunc) return false;"),
    ("trailing bytes after an approval", CORE, "    return got_code && tail_clean(&j);", "    return got_code;"),
    ("trailing bytes after a start", CORE, "got_life && tail_clean(&j);", "got_life;"),
    ("an ended poll keeps its codes", CORE, "    if (go == ORB_LINK_GO_END) orb_link_core_init(sm);", "    (void)0;"),
    ("an ended start keeps its codes", CORE, "    if (w) orb_link_core_init(sm);", "    (void)0;"),
    ("the NUL escape let through", CORE, "len <= ORB_LINK_RESP_MAX && !has_nul_escape(body, len);", "len <= ORB_LINK_RESP_MAX;"),
    ("an oversize answer read", CORE, "    return !over && body &&", "    return body &&"),
    ("a vowel in the user code", CORE, 'strchr("BCDFGHJKLMNPQRSTVWXZ", c)', 'strchr("ABCDEFGHIJKLMNPQRSTVWXZ", c)'),
    ("the user code's dash unchecked", CORE, "        if (i == 4) { if (s[i] != '-') return false; }\n", "        if (i == 4) continue;\n"),
    ("the device code's length unchecked", CORE, "if (!s || strlen(s) != ORB_LINK_DEVICE_LEN) return false;\n    for (int i = 0; i < ORB_LINK_DEVICE_LEN; i++)",
     "if (!s || strlen(s) < ORB_LINK_DEVICE_LEN) return false;\n    for (int i = 0; i < ORB_LINK_DEVICE_LEN; i++)"),
    ("any path accepted", CORE, "strcmp(s + n - p, path) != 0) return false;", "false) return false;"),
    ("the address's origin unchecked", CORE, "    return orb_claim_origin_ok(origin, allow_http);\n}", "    (void)allow_http;\n    return true;\n}"),
    ("expiresIn of any size", CORE, "!int_in(&t, r, ORB_LINK_LIFE_MIN_S, ORB_LINK_LIFE_SITE_MAX, life)", "!int_in(&t, r, 0, 1L << 40, life)"),
    ("a fractional number taken", CORE, "    if ((double)v != t->num) return false;\n", ""),
    ("a no on the card claims", CORE, "    if (!yes) {\n        orb_link_core_init(sm);\n        return false;\n    }\n", ""),
    ("cancel takes the claim's call", CORE, "sm->state != ORB_LINK_IDLE && sm->state != ORB_LINK_CLAIMING;", "sm->state != ORB_LINK_IDLE;"),
    ("a second begin restarts", CORE, "    if (sm->state != ORB_LINK_IDLE) return false;\n    orb_link_core_init(sm);",
     "    orb_link_core_init(sm);"),
    ("the start's 429 retried forever", CORE, "    if (status == 429) {\n        if (!sm->start_retried) {", "    if (status == 429) {\n        if (true) {"),
    ("the card's format through printf", CORE, '        if (!strncmp(p, "{a}", 3)) v = a;', '        if (!strncmp(p, "%s", 2)) v = a;'),
    ("the card cut instead of refused", CORE, "            if (at + n >= cap) { out[0] = '\\0'; return -1; }",
     "            if (at + n >= cap) break;"),
    ("a control byte in the name sent", CORE, "if ((unsigned char)name[i] < 0x20 || (unsigned char)name[i] > 0x7e) return false;", "(void)i;"),
    ("the name unescaped", CORE, "        if (*s == '\"' || *s == '\\\\') { if (at + 1 >= cap) return -1; out[at++] = '\\\\'; }\n", ""),
    # the claim core's hand-over
    ("take while busy", CLAIM_CORE, "    if (sm->state != ORB_CLAIM_IDLE || !code || strlen(code) != ORB_CLAIM_CODE_LEN ||",
     "    if (!code || strlen(code) != ORB_CLAIM_CODE_LEN ||"),
    ("take with any origin", CLAIM_CORE, "!origin || !orb_claim_origin_ok(origin, allow_http))\n        return false;\n    memcpy(sm->code, code",
     "!origin)\n        return false;\n    memcpy(sm->code, code"),
    # the glue
    ("an injected press starts a link", "main/menu/menu_view.c", "orb_claim_link_press(input_router_press_physical())",
     "orb_claim_link_press(true)"),
    ("the glue begins without the latch", "main/net/orb_claim.c", "    } else if (physical) {                              /* only a hand starts one */",
     "    } else {"),
    ("the user code logged", "main/net/orb_claim.c", 'ESP_LOGI(TAG, "link: a code is on the glass; waiting for the site (every %u s)", (unsigned)s_lk.interval_s);',
     'ESP_LOGI(TAG, "link: code %s on the glass (every %u s)", s_lk.user, (unsigned)s_lk.interval_s);'),
    ("a host literal in the glue", "main/net/orb_claim.c", "#define LINK_DEFAULT_ORIGIN \"\"\n", "#define LINK_DEFAULT_ORIGIN \"https://theorb.studio\"\n"),
    ("the default before the stored origin", "main/net/orb_claim.c", "orb_claim_core_link_origin(s_linked_origin, s_home, LINK_DEFAULT_ORIGIN,",
     "orb_claim_core_link_origin(LINK_DEFAULT_ORIGIN, s_home, s_linked_origin,"),
    ("the claim taken without the yes", "main/net/orb_claim.c", "const bool took = yes && orb_claim_core_take(",
     "const bool took = orb_claim_core_take("),
    ("the takeover card says USB on this road", "main/net/orb_claim.c", "ORB_LINK_W_TAKEOVER_BODY, s_lk.account,", "ORB_CLAIM_W_TAKEOVER_BODY, s_lk.account,"),
    ("the menu put away keeps the link", "main/menu/menu_view.c", "    if (!armed) orb_claim_link_leave();        /* WL: the code leaves the glass with the menu */\n", ""),
    ("the QR too small for the longest link", "main/menu/menu_view.c", "#define QR_VER_MAX 5 ", "#define QR_VER_MAX 4 "),
    ("the QR never rests", "main/menu/menu_view.c", " &&\n           orb_claim_link_state() == ORB_LINK_SHOWING && esp_timer_get_time() < s_link_qr_until;",
     " &&\n           orb_claim_link_state() == ORB_LINK_SHOWING;"),
    ("a sentence spelt on the page", "main/menu/menu_view.c", "    return ORB_LINK_W_PAGE;\n}", "    return \"LINK TO ACCOUNT\";\n}"),
    ("a long card body", "main/net/orb_claim_words.h", '#define ORB_LINK_W_ASK_BODY  "To {a} on {h}. Press to link it; turn to refuse."',
     '#define ORB_LINK_W_ASK_BODY  "To {a} on {h}. Press the knob once to link this orb to that account; turn the knob or wait a minute to refuse it."'),
    ("the Kconfig default changed to http", "main/Kconfig", 'default "https://theorb.studio"', 'default "http://theorb.studio"'),
    # SM: the site move
    ("SM the poll's move answer asks instead", CORE, "        if (sm->move) {\n            /* SM R2",
     "        if (0) {\n            /* SM R2"),
    ("SM the begin forgets it is a move", CORE, "    sm->move = true;\n", "    sm->move = false;\n"),
    ("SM B may be cleartext", CORE,
     "    if (sm->state != ORB_LINK_IDLE || !origin || !orb_claim_origin_ok(origin, false)) return false;",
     "    if (sm->state != ORB_LINK_IDLE || !origin) return false;"),
    ("SM a move begins over a live link", CORE,
     "    if (sm->state != ORB_LINK_IDLE || !origin ||", "    if (!origin ||"),
    ("SM the code body outlives the show", CORE,
     "    if (!sm->move || sm->state != ORB_LINK_SHOWING || !orb_link_user_ok(sm->user)) return -1;",
     "    if (!sm->move || !orb_link_user_ok(sm->user)) return -1;"),
    ("SM the report retries forever", CORE, "        if (!sm->report_retried) {\n            uint32_t s = retry_after_s",
     "        if (true) {\n            uint32_t s = retry_after_s"),
    ("SM a lost report re-sent blind", CORE,
     '    default:               return "site-silent";   /* BF §14, LOST: a report is never re-sent blind */',
     '    default:               if (!sm->report_retried) { sm->report_retried = true; *retry_ms = 3000; return NULL; } return "site-silent";'),
    ("A14.4 a lost start read as no-internet", CORE, '    default:               return "site-silent";     /* BF §14, LOST',
     '    default:               return "no-internet";     /* BF §14, LOST'),
    ("A14.4 a poll with no route read as silence", CORE, '    case ORB_LINK_T_CONNECT: return failed(sm, now_us, "no-internet", word);  /* no lease, DNS, route */\n', ""),
    ("SM the done body ignores the verdict", CORE, "    if (failed) {\n        if (!report_word_ok(failed)) return 0;",
     "    if (0) {\n        if (!report_word_ok(failed)) return 0;"),
    ("SM the done body speaks with no site B", CORE, "    if (!to || !to[0]) return 0;\n    int at = 0;\n    if (failed)",
     "    if (!to) return 0;\n    int at = 0;\n    if (failed)"),
    ("BF16 a redirect read as server (start)", CORE, '    if (status >= 300 && status < 400) return "redirect";   /* BF §16: never followed (a login proxy) */\n', ""),
    ("BF16 a redirect read as server (poll)", CORE, '    if (status >= 300 && status < 400) { *word = "redirect"; return ORB_LINK_GO_END; }   /* BF §16 */\n', ""),
    ("BF16 the owed report retried forever", CORE, " || r->tries >= ORB_LINK_REPORT_TRIES)", ")"),
    ("BF16 a 2xx not heard", CORE, "(transport == ORB_LINK_T_STATUS && status >= 200 && status < 300) || ", ""),
    ("BF16 any 3xx heard", CORE, "status >= 200 && status < 300)", "status >= 200 && status < 400)"),
    ("BF16 a report owed for a word move/done refuses", CORE, "        !report_word_ok(word) || strlen(word) >= sizeof r->word)",
     "        strlen(word) >= sizeof r->word)"),
    ("SM the header outlives the code", CORE,
     "    if (!sm->move || (sm->state != ORB_LINK_STARTING && sm->state != ORB_LINK_SHOWING)) return false;",
     "    if (!sm->move) return false;"),
    ("SM a turn-away says nothing", "main/net/orb_claim.c",
     '            attempt("link decline", s_origin, LINK_DECLINE_PATH, dbody, dlen, NULL, ua, &tr, &status, &ra);\n', ""),
    ("SM B gets A's token", "main/net/orb_claim.c",
     'attempt("move code", from, MOVE_CODE_PATH', 'attempt("move code", to, MOVE_CODE_PATH'),
    ("SM the token outlives the report", "main/net/orb_claim.c",
     "    wipe(s_bearer, sizeof s_bearer);                   /* A's token: kept only until this report */\n", ""),
    ("SM a stopped move reports a failure", "main/net/orb_claim.c",
     "static void move_abandon(void)\n{\n    wipe(s_bearer, sizeof s_bearer);\n}",
     'static void move_abandon(void)\n{\n    attempt("move done", s_origin, MOVE_DONE_PATH, NULL, 0, s_bearer, "", &tr, &status, &ra);\n    wipe(s_bearer, sizeof s_bearer);\n}'),
    ("SM the takeover card on the move's road", "main/net/orb_claim.c", "    if (s_move_via) return word;\n", ""),
    ("SM the press road dispatches to the move", "main/net/orb_claim.c", "    if (moved) { move_run(); return; }",
     "    if (0) { move_run(); return; }"),
    ("SM the claim at B taken over http", "main/net/orb_claim.c",
     "orb_claim_core_take(&s_sm, s_lk.code, to, false, now_us())", "orb_claim_core_take(&s_sm, s_lk.code, to, CLAIM_ALLOW_HTTP, now_us())"),
    ("SM a move begun from a busy orb", "main/net/orb_claim.c",
     "    if (s_lk.state == ORB_LINK_IDLE && s_sm.state == ORB_CLAIM_IDLE && s_linked_origin[0] &&",
     "    if (s_linked_origin[0] &&"),
    ("SM the header word spelt on the glue", "main/net/orb_claim.c",
     "orb_link_core_move_header(&s_lk, ORB_LINK_W_MOVE_TO, out, outsz)", 'orb_link_core_move_header(&s_lk, "Moving to %s", out, outsz)'),
]


def run_suite(exe, files, cfiles):
    return core_checks(exe) + card_checks(exe, words_of(files["main/net/orb_claim_words.h"])) + lint_checks(files, cfiles)


def main():
    files = {p: read(*p.split("/")) for p in SOURCES}
    cfiles = all_c_files()
    try:
        exe = build()
    except RuntimeError as e:
        print(e)
        return 1
    fails = run_suite(exe, files, cfiles)
    for f in fails:
        print("FAIL", f)
    if fails:
        print("host_link_test: %d FAILED" % len(fails))
        return 1
    print("host_link_test: all checks pass")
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
            if rel in (os.path.relpath(CORE, ROOT), os.path.relpath(CLAIM_CORE, ROOT)):
                try:
                    d = tempfile.mkdtemp(prefix="link-m-")
                    if rel == os.path.relpath(CORE, ROOT):
                        mexe = build(core_src=mutated, out_dir=d, strict=False)
                    else:
                        cc = os.path.join(d, "orb_claim_core.c")
                        open(cc, "w").write(mutated)
                        mexe = build_with_claim(cc, d)
                except RuntimeError:
                    print("mutant killed (no compile): %s" % name)
                    continue
                try:
                    mf = core_checks(mexe) + card_checks(mexe, words_of(files["main/net/orb_claim_words.h"]))
                except RuntimeError:               # a mutant a sanitizer stops is a killed mutant
                    print("mutant killed (harness aborted): %s" % name)
                    continue
            else:
                f2 = dict(files)
                c2 = dict(cfiles)
                f2[rel] = mutated
                if rel in c2:
                    c2[rel] = mutated
                mf = card_checks(exe, words_of(f2["main/net/orb_claim_words.h"])) + lint_checks(f2, c2)
            if mf:
                print("mutant killed: %s (%d checks)" % (name, len(mf)))
            else:
                print("MUTANT SURVIVED: %s" % name)
                survived.append(name)
        if survived:
            print("host_link_test: %d mutants survived" % len(survived))
            return 1
        print("host_link_test: all %d mutants killed" % len(MUTANTS))
    return 0


def build_with_claim(claim_src, d):
    """The harness with a mutated claim core beside the real link core."""
    h = os.path.join(d, "harness.c")
    open(h, "w").write(HARNESS)
    exe = os.path.join(d, "link")
    cmd = ["gcc", "-std=c11", "-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
           "-I", NET, "-I", os.path.join(ROOT, "main", "app"), "-o", exe, h, CORE, claim_src, JSON]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("COMPILE failed:\n" + r.stderr[-3000:])
    return exe


if __name__ == "__main__":
    sys.exit(main())
