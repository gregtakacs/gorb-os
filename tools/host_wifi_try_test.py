#!/usr/bin/env python3
"""WM §9 host suite: docs/specs/wm-design.md — the try's decision core (main/net/orb_wtry.c),
compiled verbatim with gcc and driven on a bench timeline with no radio.

The finding: a join on a RUNNING orb that the new network refused kept the station hunting that
network until the rescue rebooted the orb into its hotspot. The try ends that: the second refusal,
or 30 s with no lease, puts the stored network back — and the core owns every one of those
decisions, so they all run here. The glue (orb_net.c) needs the IDF and is pinned as text.

   T1 test_second_refusal_ends_the_try     two counted refusals → returning, why = the second
        refusal's word, one owed apply, spent once. (M1, M4 die here.)
   T2 test_self_inflicted_is_never_counted three self-inflicted leaves, refusals 0, the window
        runs its full 30 s anyway. (M2.)
   T3 test_lease_commits                   one refusal then a lease: joined, DO_COMMIT, the moved
        flag spends once, the try after it starts clean.
   T4 test_limit                           29999 ms says nothing, 30000 ms says no-answer. (M3.)
   T5 test_lease_just_after_the_limit      returning with the old pair not yet applied still
        commits; the owed apply is then nobody's duty.
   T6 test_back                            returning → applied → old lease → back, the door
        reopens, and it is the old network's address.
   T7 test_busy                            start while busy touches nothing; idle and the settled
        states are not busy.
   T8 test_json_shapes                     §1.1 byte for byte, left_s rounding, cap refusal with
        an emptied buffer.
   T9 test_creds_table                     §1.3's rule both ways, including the two shapes a
        naive length check refuses.
   T10 test_escaper                        escapes, drops, refuses a cap too small rather than
        write half a string.
   glue  §2.4's pins on orb_net.c as text: the two error literals, the refusal order at the join
        door, the rescue gate, the scan refusal, the lease gate, the tables, the serial lines.
   --mutations  seven broken rules, each turning the suite red: four in the core, three in the
        glue text (rescue gate, scan refusal, commit on any lease).

Times are milliseconds of uptime, the clock esp_timer answers and orb_net.c passes.

  python3 tools/host_wifi_try_test.py             compile the fixture, run the cases, lint
  python3 tools/host_wifi_try_test.py --mutations break each rule, require the suite to go red
"""
import json
import os
import pathlib
import re
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parent.parent
CORE = REPO / "main/net/orb_wtry.c"
HDR = REPO / "main/net/orb_wtry.h"
GLUE = REPO / "main/net/orb_net.c"
CMAKE = REPO / "main/CMakeLists.txt"
AUTHC = REPO / "main/net/orb_auth.c"
WORDS = REPO / "main/net/words.en.json"
GOAUTH = REPO / "tools/orb-manager/internal/orbauth/orbauth.go"
GATE = REPO / "tools/host_auth_gate_test.py"
CONTRACT = REPO / "tools/orb-manager/device_contract_test.go"
GLUEH = REPO / "main/net/orb_net.h"
HEAD = HDR           # the tail below calls the header by its build-time name
AUTH = AUTHC


def hx(s):
    """Strings cross stdin hex-encoded: an SSID may hold spaces and quotes, and a control byte
    must survive the trip to prove the core drops it. The empty string is the literal `-`."""
    return "-" if s == "" else s.encode().hex()


_HARNESS = r'''
#include <stdio.h>
#include <string.h>
#include "core.h"

static orb_wtry_t g;
static int64_t now_g;

static int hex2bin(const char *s, char *out, int cap)
{
    if (!strcmp(s, "-")) { out[0] = '\0'; return 0; }
    int n = 0;
    for (const char *p = s; p[0] && p[1]; p += 2) {
        int v;
        if (sscanf(p, "%2x", &v) != 1) return -1;
        if (n + 1 >= cap) return -1;
        out[n++] = (char)v;
    }
    out[n] = '\0';
    return n;
}

/* The canonical line: every verb answers with the whole state, so a wrong word reads as a diff.
 * JSON last, because an SSID may hold a space. */
static void out(const char *tag, int d)
{
    char js[512];
    const int n = orb_wtry_json(&g, now_g, js, sizeof js);
    printf("%s DO=%d ST=%d RF=%u BUSY=%d WHY=%s IP=%s JSONLEN=%d JSON=%s\n",
           tag, d, g.st, (unsigned)g.refusals, orb_wtry_busy(&g) ? 1 : 0,
           g.why, g.ip, n, n >= 0 ? js : "");
    fflush(stdout);
}

int main(void)
{
    orb_wtry_init(&g);
    out("INIT", 0);
    char ln[1024];
    while (fgets(ln, sizeof ln, stdin) != NULL) {
        char a1[512], a2[512];
        long long t = 0;
        int i = 0;
        char s1[192], s2[192];
        if (!strncmp(ln, "start ", 6) && sscanf(ln, "start %511s %511s %lld", a1, a2, &t) == 3) {
            now_g = t;
            if (hex2bin(a1, s1, sizeof s1) < 0 || hex2bin(a2, s2, sizeof s2) < 0) { printf("BAD\n"); continue; }
            out("START", orb_wtry_start(&g, s1, s2, t));
        } else if (!strncmp(ln, "refused ", 8) && sscanf(ln, "refused %511s %d %lld", a1, &i, &t) == 3) {
            now_g = t;
            if (hex2bin(a1, s1, sizeof s1) < 0) { printf("BAD\n"); continue; }
            out("REFUSED", orb_wtry_refused(&g, s1, i != 0, t));
        } else if (!strncmp(ln, "tick ", 5) && sscanf(ln, "tick %lld", &t) == 1) {
            now_g = t;
            out("TICK", orb_wtry_tick(&g, t));
        } else if (!strncmp(ln, "lease ", 6) && sscanf(ln, "lease %511s %lld", a1, &t) == 2) {
            now_g = t;
            if (hex2bin(a1, s1, sizeof s1) < 0) { printf("BAD\n"); continue; }
            out("LEASE", orb_wtry_lease(&g, s1, t));
        } else if (!strncmp(ln, "json ", 5) && sscanf(ln, "json %lld", &t) == 1) {
            now_g = t;
            out("JSON", 0);
        } else if (!strncmp(ln, "cap ", 4) && sscanf(ln, "cap %lld %d", &t, &i) == 2) {
            now_g = t;
            char big[512];
            memset(big, 0, sizeof big);
            const int n = orb_wtry_json(&g, t, big, (size_t)i);
            printf("CAP ST=%d RF=%u BUSY=%d WHY=%s IP=%s JSONLEN=%d EMPTY=%d\n",
                   g.st, (unsigned)g.refusals, orb_wtry_busy(&g) ? 1 : 0, g.why, g.ip,
                   n, n < 0 && i > 0 && big[0] == '\0' ? 1 : 0);
        } else if (!strncmp(ln, "creds ", 6) && sscanf(ln, "creds %511s %511s", a1, a2) == 2) {
            if (hex2bin(a1, s1, sizeof s1) < 0 || hex2bin(a2, s2, sizeof s2) < 0) { printf("BAD\n"); continue; }
            const char *w = orb_wtry_creds_why(s1, s2);
            printf("CREDS OK=%d WHY=%s\n", w == NULL, w ? w : "-");
        } else if (!strncmp(ln, "esc ", 4) && sscanf(ln, "esc %511s %d", a1, &i) == 2) {
            if (hex2bin(a1, s1, sizeof s1) < 0) { printf("BAD\n"); continue; }
            char dst[256];
            memset(dst, 0, sizeof dst);                                          /* deterministic -1 lines */
            if (i >= 0 && i < (int)sizeof dst) dst[i] = 'X';              /* fence byte */
            const size_t n = orb_wtry_esc(dst, (size_t)i, s1);
            printf("ESC LEN=%lld FENCE=%c BODY=%s\n",
                   n == (size_t)-1 ? -1LL : (long long)n,
                   i >= 0 && i < (int)sizeof dst ? dst[i] : '?', n == (size_t)-1 ? "" : dst);
        } else if (!strncmp(ln, "olddue ", 7) && sscanf(ln, "olddue %lld", &t) == 1) {
            now_g = t;
            out("OLDDUE", orb_wtry_old_due(&g) ? 1 : 0);
        } else if (!strncmp(ln, "moved ", 6) && sscanf(ln, "moved %lld", &t) == 1) {
            now_g = t;
            char ip[16];
            out("MOVED", orb_wtry_moved_take(&g, ip) ? 1 : 0);
        } else if (!strncmp(ln, "logtake", 7)) {
            const int owed = orb_wtry_log_owed(&g) ? 1 : 0;
            printf("LOG OWED=%d TAKE=%d", owed, orb_wtry_log_take(&g) ? 1 : 0);
            printf(" AGAIN=%d\n", orb_wtry_log_take(&g) ? 1 : 0);
            fflush(stdout);
        } else if (!strncmp(ln, "busy ", 5) && sscanf(ln, "busy %lld", &t) == 1) {
            now_g = t;
            out("BUSY", 0);
        } else if (!strncmp(ln, "init", 4)) {
            orb_wtry_init(&g);
            now_g = 0;
            out("INIT", 0);
        }
    }
    return 0;
}
'''

CASES = []          # (name, [(input, expected), ...]), filled by @case below


def case(fn):
    CASES.append(("test_" + fn.__name__, fn()))
    return fn


def j(body):
    return "JSONLEN=%d JSON=%s" % (len(body), body)


IDLE = j('{"state":"idle"}')


STN = {"idle": 0, "trying": 1, "joined": 2, "returning": 3, "back": 4}
DON = {"NONE": 0, "NEW": 1, "COMMIT": 2, "OLD": 3, "BUSY": -1}


def L(tag, do, st, rf=0, busy=0, why="", ip="", body=""):
    """The canonical line the fixture answers with, spelled from the case's point of view."""
    return (f"{tag} DO={DON[do]} ST={STN[st]} RF={rf} BUSY={busy} WHY={why} IP={ip} "
            + j(body))


def S(step):
    """Case shorthand: (verb args..., expected line)."""
    return step


@case
def second_refusal_ends_the_try():
    """T1, §1.2: one refusal is a count, the second is the answer. why rides the RETURNING
    body as the second refusal's word — the ladder's own first no is not an ending (§8's
    AUTH_EXPIRE row), and M1 (a limit off by one) and M4 (an owed apply handed twice) die here."""
    b_try = '{"state":"trying","ssid":"NetA","from":"Home","left_s":30}'
    b_try29 = '{"state":"trying","ssid":"NetA","from":"Home","left_s":29}'
    b_ret = '{"state":"returning","ssid":"NetA","from":"Home","why":"auth-fail"}'
    return [
        ("init", "INIT DO=0 ST=0 RF=0 BUSY=0 WHY= IP= " + IDLE),
        (f"start {hx('NetA')} {hx('Home')} 1000", L("START", "NEW", "trying", busy=1, body=b_try)),
        (f"refused {hx('wrong-key')} 0 2000", L("REFUSED", "NONE", "trying", rf=1, busy=1, body=b_try29)),
        (f"refused {hx('auth-fail')} 0 2500", L("REFUSED", "OLD", "returning", rf=2, busy=1,
                                                why="auth-fail", body=b_ret)),
        ("olddue 2600", L("OLDDUE", "NONE", "returning", rf=2, busy=1, why="auth-fail",
                          body=b_ret).replace("DO=0", "DO=1", 1)),
        ("olddue 2700", L("OLDDUE", "NONE", "returning", rf=2, busy=1, why="auth-fail", body=b_ret)),
    ]


@case
def self_inflicted_is_never_counted():
    """T2, §8: the lease watchdog's own drop and the ladder's own disconnect must not end a try —
    a flapping AP would read as three refusals by a network that never answered. The window
    still runs its full 30 s and ends as no-answer, which is M2's death."""
    b30 = '{"state":"trying","ssid":"B","from":"A","left_s":30}'
    b1 = '{"state":"trying","ssid":"B","from":"A","left_s":1}'
    bna = '{"state":"returning","ssid":"B","from":"A","why":"no-answer"}'
    return [
        ("init", "INIT DO=0 ST=0 RF=0 BUSY=0 WHY= IP= " + IDLE),
        (f"start {hx('B')} {hx('A')} 0", L("START", "NEW", "trying", busy=1, body=b30)),
        (f"refused {hx('assoc-fail')} 1 1000", L("REFUSED", "NONE", "trying", busy=1, body='{"state":"trying","ssid":"B","from":"A","left_s":29}')),
        (f"refused {hx('assoc-fail')} 1 2000", L("REFUSED", "NONE", "trying", busy=1, body='{"state":"trying","ssid":"B","from":"A","left_s":28}')),
        (f"refused {hx('assoc-fail')} 1 3000", L("REFUSED", "NONE", "trying", busy=1, body='{"state":"trying","ssid":"B","from":"A","left_s":27}')),
        (f"tick 29999", L("TICK", "NONE", "trying", busy=1, body=b1)),
        (f"tick 30000", L("TICK", "OLD", "returning", busy=1, why="no-answer", body=bna)),
    ]


@case
def lease_commits():
    """T3, §1.2: the lease IS the answer. One refusal on the way is forgotten, the commit
    action comes back with the joined body, and the moved flag is a take — wm-3 asks once."""
    b1 = '{"state":"trying","ssid":"NewNet","from":"Home","left_s":30}'
    bj = '{"state":"joined","ssid":"NewNet","ip":"10.0.0.5"}'
    # `RF=1` on the joined lines is the truth the struct keeps: the try was refused once
    # before it answered, and `refusals` describes the try on screen, not the next one.
    return [
        ("init", "INIT DO=0 ST=0 RF=0 BUSY=0 WHY= IP= " + IDLE),
        (f"start {hx('NewNet')} {hx('Home')} 0", L("START", "NEW", "trying", busy=1, body=b1)),
        (f"refused {hx('wrong-key')} 0 500", L("REFUSED", "NONE", "trying", rf=1, busy=1,
                                               body='{"state":"trying","ssid":"NewNet","from":"Home","left_s":30}')),
        (f"lease {hx('10.0.0.5')} 4000", L("LEASE", "COMMIT", "joined", rf=1, busy=0, ip="10.0.0.5", body=bj)),
        ("moved 4100", L("MOVED", "NONE", "joined", rf=1, busy=0, ip="10.0.0.5", body=bj).replace("DO=0", "DO=1", 1)),
        ("moved 4200", L("MOVED", "NONE", "joined", rf=1, busy=0, ip="10.0.0.5", body=bj)),
        (f"start {hx('NextOne')} {hx('NewNet')} 5000",
         L("START", "NEW", "trying", busy=1,
           body='{"state":"trying","ssid":"NextOne","from":"NewNet","left_s":30}')),
    ]


@case
def a_finished_try_owes_no_line():
    """v1.9.16 bench, CRASH 1: a move joined, and a beacon timeout a minute later printed
    `WIFI-TRY {"state":"joined",...}` again from sys_evt, whose stack then overflowed. The line
    is owed once per change: a start, a counted refusal, the lease that answers. A disconnect
    or reconnect of a finished try, a self-inflicted leave and a tick that changes nothing owe
    nothing, so the event handler has nothing to post and the net task nothing to print."""
    bj = '{"state":"joined","ssid":"IoT","ip":"192.168.2.32"}'
    return [
        ("init", "INIT DO=0 ST=0 RF=0 BUSY=0 WHY= IP= " + IDLE),
        ("logtake", "LOG OWED=0 TAKE=0 AGAIN=0"),
        (f"start {hx('IoT')} {hx('Home')} 0", L("START", "NEW", "trying", busy=1,
                                                body='{"state":"trying","ssid":"IoT","from":"Home","left_s":30}')),
        ("logtake", "LOG OWED=1 TAKE=1 AGAIN=0"),
        (f"refused {hx('assoc-leave')} 1 300", L("REFUSED", "NONE", "trying", busy=1,
                                                 body='{"state":"trying","ssid":"IoT","from":"Home","left_s":30}')),
        ("logtake", "LOG OWED=0 TAKE=0 AGAIN=0"),
        ("tick 1000", L("TICK", "NONE", "trying", busy=1,
                        body='{"state":"trying","ssid":"IoT","from":"Home","left_s":29}')),
        ("logtake", "LOG OWED=0 TAKE=0 AGAIN=0"),
        (f"lease {hx('192.168.2.32')} 2000", L("LEASE", "COMMIT", "joined", ip="192.168.2.32", body=bj)),
        ("logtake", "LOG OWED=1 TAKE=1 AGAIN=0"),
        (f"refused {hx('beacon-timeout')} 0 55000", L("REFUSED", "NONE", "joined", ip="192.168.2.32", body=bj)),
        ("logtake", "LOG OWED=0 TAKE=0 AGAIN=0"),
        (f"lease {hx('192.168.2.32')} 60000", L("LEASE", "NONE", "joined", ip="192.168.2.32", body=bj)),
        ("tick 90000", L("TICK", "NONE", "joined", ip="192.168.2.32", body=bj)),
        ("logtake", "LOG OWED=0 TAKE=0 AGAIN=0"),
    ]


@case
def a_wrong_password_returns_once():
    """v1.9.16 bench, 9a / CRASH 2: two wrong-key refusals. The `returning` line is owed once
    (it printed twice, then sys_evt overflowed), the old network is owed once, and a third
    refusal (the ladder retrying the new pair before the re-apply lands) changes nothing."""
    b_ret = '{"state":"returning","ssid":"IoT","from":"Home","why":"wrong-key"}'
    return [
        ("init", "INIT DO=0 ST=0 RF=0 BUSY=0 WHY= IP= " + IDLE),
        (f"start {hx('IoT')} {hx('Home')} 0", L("START", "NEW", "trying", busy=1,
                                                body='{"state":"trying","ssid":"IoT","from":"Home","left_s":30}')),
        ("logtake", "LOG OWED=1 TAKE=1 AGAIN=0"),
        (f"refused {hx('wrong-key')} 0 7800", L("REFUSED", "NONE", "trying", rf=1, busy=1,
                                                body='{"state":"trying","ssid":"IoT","from":"Home","left_s":23}')),
        ("logtake", "LOG OWED=1 TAKE=1 AGAIN=0"),
        (f"refused {hx('wrong-key')} 0 17500", L("REFUSED", "OLD", "returning", rf=2, busy=1, why="wrong-key", body=b_ret)),
        ("logtake", "LOG OWED=1 TAKE=1 AGAIN=0"),
        (f"refused {hx('wrong-key')} 0 17600", L("REFUSED", "NONE", "returning", rf=2, busy=1, why="wrong-key", body=b_ret)),
        ("logtake", "LOG OWED=0 TAKE=0 AGAIN=0"),
        ("olddue 17700", L("OLDDUE", "NONE", "returning", rf=2, busy=1, why="wrong-key", body=b_ret).replace("DO=0", "DO=1", 1)),
        ("logtake", "LOG OWED=0 TAKE=0 AGAIN=0"),
        (f"lease {hx('192.168.2.32')} 20000", L("LEASE", "NONE", "back", rf=2, why="wrong-key", ip="192.168.2.32",
                                                body='{"state":"back","ssid":"IoT","from":"Home","ip":"192.168.2.32","why":"wrong-key"}')),
        ("logtake", "LOG OWED=1 TAKE=1 AGAIN=0"),
    ]


@case
def limit():
    """T4, §1.2: 29999 ms after t0 the try still stands; at exactly 30000 it ends as no-answer.
    The core's `>=` is what makes the glue's early-fire-tolerant timer exact (M3 flips it)."""
    b1 = '{"state":"trying","ssid":"S","from":"H","left_s":1}'
    return [
        ("init", "INIT DO=0 ST=0 RF=0 BUSY=0 WHY= IP= " + IDLE),
        (f"start {hx('S')} {hx('H')} 10000",
         L("START", "NEW", "trying", busy=1, body='{"state":"trying","ssid":"S","from":"H","left_s":30}')),
        ("tick 39999", L("TICK", "NONE", "trying", busy=1, body=b1)),
        ("tick 40000", L("TICK", "OLD", "returning", busy=1, why="no-answer",
                         body='{"state":"returning","ssid":"S","from":"H","why":"no-answer"}')),
        ("busy 40001", L("BUSY", "NONE", "returning", busy=1, why="no-answer",
                         body='{"state":"returning","ssid":"S","from":"H","why":"no-answer"}')),
    ]


@case
def lease_just_after_the_limit_still_keeps():
    """T5, §1.2's parenthesis: the new network answered just as the limit passed. Returning
    with the old pair NOT yet applied keeps the commit — the answer came, which is all the
    rule ever cared about — and the owed apply evaporates with it."""
    return [
        ("init", "INIT DO=0 ST=0 RF=0 BUSY=0 WHY= IP= " + IDLE),
        (f"start {hx('N2')} {hx('Old')} 0", L("START", "NEW", "trying", busy=1,
                                              body='{"state":"trying","ssid":"N2","from":"Old","left_s":30}')),
        ("tick 30000", L("TICK", "OLD", "returning", busy=1, why="no-answer",
                         body='{"state":"returning","ssid":"N2","from":"Old","why":"no-answer"}')),
        (f"lease {hx('192.168.1.9')} 30100", L("LEASE", "COMMIT", "joined",
                                               body='{"state":"joined","ssid":"N2","ip":"192.168.1.9"}', ip="192.168.1.9")),
        ("olddue 30200", L("OLDDUE", "NONE", "joined", body='{"state":"joined","ssid":"N2","ip":"192.168.1.9"}', ip="192.168.1.9")),
    ]


@case
def back():
    """T6, §1.2: after the old pair went back in, the old network's lease is a `back` — the
    door reopened with the address the owner came back for, and the next join starts clean.
    A refusal in `back` is the stored network's ladder talking, not the try's business."""
    bn = '{"state":"returning","ssid":"Cafe","from":"Home","why":"no-answer"}'
    bb = '{"state":"back","ssid":"Cafe","from":"Home","ip":"10.1.2.3","why":"no-answer"}'
    # the WHY column carries the settle's word into `back` because the body does: the
    # column and the JSON are the same struct, and a try that came back says why it came back.
    return [
        ("init", "INIT DO=0 ST=0 RF=0 BUSY=0 WHY= IP= " + IDLE),
        (f"start {hx('Cafe')} {hx('Home')} 0", L("START", "NEW", "trying", busy=1,
                                                 body='{"state":"trying","ssid":"Cafe","from":"Home","left_s":30}')),
        ("tick 30000", L("TICK", "OLD", "returning", busy=1, why="no-answer", body=bn)),
        ("olddue 30050", L("OLDDUE", "NONE", "returning", busy=1, why="no-answer", body=bn).replace("DO=0", "DO=1", 1)),
        (f"lease {hx('10.1.2.3')} 33000", L("LEASE", "NONE", "back", why="no-answer", ip="10.1.2.3", body=bb)),
        ("busy 33100", L("BUSY", "NONE", "back", why="no-answer", ip="10.1.2.3", body=bb)),
        (f"refused {hx('wrong-key')} 0 34000", L("REFUSED", "NONE", "back", why="no-answer",
                                                 ip="10.1.2.3", body=bb)),
        (f"start {hx('Again')} {hx('Home')} 35000", L("START", "NEW", "trying", busy=1,
                                                      body='{"state":"trying","ssid":"Again","from":"Home","left_s":30}')),
    ]


@case
def busy():
    """T7, §1.2 and the 409 rows: a start while a try runs answers -1 and touches NOTHING —
    same ssid, same t0, same refusals, the first try's window still counting. Idle and the
    two settled states are not busy, which is what reopens the doors."""
    b = '{"state":"trying","ssid":"First","from":"Home","left_s":30}'
    return [
        ("init", "INIT DO=0 ST=0 RF=0 BUSY=0 WHY= IP= " + IDLE),
        ("busy 0", "BUSY DO=0 ST=0 RF=0 BUSY=0 WHY= IP= " + IDLE),
        (f"start {hx('First')} {hx('Home')} 5000", L("START", "NEW", "trying", busy=1, body=b)),
        (f"start {hx('Second')} {hx('Home')} 5100", L("START", "BUSY", "trying", busy=1, body=b)),
        (f"refused {hx('wrong-key')} 0 5200", L("REFUSED", "NONE", "trying", rf=1, busy=1, body=b)),
        (f"lease {hx('10.9.9.9')} 6000", L("LEASE", "COMMIT", "joined", rf=1, ip="10.9.9.9",
                                           body='{"state":"joined","ssid":"First","ip":"10.9.9.9"}')),
        ("busy 6100", "BUSY DO=0 ST=2 RF=1 BUSY=0 WHY= IP=10.9.9.9 "
         + j('{"state":"joined","ssid":"First","ip":"10.9.9.9"}')),
    ]


@case
def json_shapes():
    """T8, §1.1 byte for byte: the five sentences, the escaping they promise, left_s rounding
    UP at the start of the window (M10's lesson from the scan suite, borrowed), the clamp to
    0 after the limit while a tick is still on the queue, and a cap that cannot hold a body
    refused whole with the buffer emptied — never half a string."""
    bq = '{"state":"trying","ssid":"A \\"B\\" \\\\C","from":"x","left_s":30}'
    return [
        ("init", "INIT DO=0 ST=0 RF=0 BUSY=0 WHY= IP= " + IDLE),
        (f"start {hx('A \"B\" \\C')} {hx('x')} 0", L("START", "NEW", "trying", busy=1, body=bq)),
        ("json 29500", L("JSON", "NONE", "trying", busy=1,
                         body='{"state":"trying","ssid":"A \\"B\\" \\\\C","from":"x","left_s":1}')),
        ("json 30000", L("JSON", "NONE", "trying", busy=1,
                         body='{"state":"trying","ssid":"A \\"B\\" \\\\C","from":"x","left_s":0}')),
        ("json 60000", L("JSON", "NONE", "trying", busy=1,
                         body='{"state":"trying","ssid":"A \\"B\\" \\\\C","from":"x","left_s":0}')),
        ("cap 60000 61", "CAP ST=1 RF=0 BUSY=1 WHY= IP= JSONLEN=-1 EMPTY=1"),
        ("cap 60000 62", "CAP ST=1 RF=0 BUSY=1 WHY= IP= JSONLEN=61 EMPTY=0"),
        ("init", "INIT DO=0 ST=0 RF=0 BUSY=0 WHY= IP= " + IDLE),
        ("cap 0 16", "CAP ST=0 RF=0 BUSY=0 WHY= IP= JSONLEN=-1 EMPTY=1"),
    ]


@case
def creds_table():
    """T9, §1.3's table — the same one the page checks locally and both device doors apply.
    The two shapes a naive length check refuses (the 64-hex raw key, the 8-byte shortest WPA2
    passphrase) must pass; the 64-non-hex impostor must not."""
    def c(ssid, pw, ok, why):
        return (f"creds {hx(ssid) if ssid else '-'} {hx(pw) if pw else '-'}", f"CREDS OK={ok} WHY={why}")
    return [
        ("init", "INIT DO=0 ST=0 RF=0 BUSY=0 WHY= IP= " + IDLE),
        c("", "whatever12", 0, "ssid_required"),
        c("a" * 33, "whatever12", 0, "ssid_required"),
        c("caf\x1f", "whatever12", 0, "ssid_required"),           # a control byte is not a name
        c("del\x7f", "whatever12", 0, "ssid_required"),
        c("ok", "", 1, "-"),                                      # open is a pair — the door decides presence
        c("ok", "a" * 7, 0, "pass_rejected"),                     # too short for WPA
        c("ok", "a" * 8, 1, "-"),
        c("ok", "a" * 63, 1, "-"),
        c("ok", "ABCDEF0123456789" * 4, 1, "-"),                  # the raw 256-bit key
        c("ok", "ABCDEF012345678" * 7 + "0g", 0, "pass_rejected"),  # 64 bytes, not hex
        c("ok", "a" * 65, 0, "pass_rejected"),
        c("ok", "short\x01key", 0, "pass_rejected"),              # a control byte is not a passphrase
    ]


@case
def escaper():
    """T10, §1.1's promise: `"` and `\\` escaped, control bytes dropped (not escaped — they are
    not characters), and a cap that cannot hold the NUL-terminated whole gets -1 with nothing
    written past it (the fence byte proves it)."""
    src = 'a"\\\x01\x7fb'                                          # a " \ SOH DEL b
    return [
        ("init", "INIT DO=0 ST=0 RF=0 BUSY=0 WHY= IP= " + IDLE),
        # the body the escaper must produce for `src` is the 6 bytes ` a \ " \ \ b`:
        # the quote doubled with a backslash, the backslash doubled, both control bytes gone.
        (f"esc {hx(src)} 7", 'ESC LEN=6 FENCE=X BODY=a\\"\\\\b'),
        (f"esc {hx(src)} 6", "ESC LEN=-1 FENCE=X BODY="),
        ("esc " + hx("abc") + " 4", "ESC LEN=3 FENCE=X BODY=abc"),
        ("esc " + hx("abc") + " 3", "ESC LEN=-1 FENCE=X BODY="),
        ("esc - 1", "ESC LEN=0 FENCE=X BODY="),
        ("esc " + hx("\x01\x02") + " 4", "ESC LEN=0 FENCE=X BODY="),
    ]


# --------------------------------------------------------------------- build and run
def build(srcdir, exe_name="wtry_harness", strict=True, sanitizers=True):
    """Compile the core VERBATIM with the harness. The fixture dir holds a copy of the
    header named `core.h` because the harness includes it under that name; `orb_wtry.c`
    comes from `srcdir`, which is the repo for the suite and a mutant copy for M-runs."""
    work = Path(tempfile.mkdtemp(prefix="orb-wtry-"))
    try:
        (work / "core.h").write_bytes(HEAD.read_bytes())
        shutil.copy(srcdir / "orb_wtry.h", work / "orb_wtry.h")
        shutil.copy(srcdir / "orb_wtry.c", work / "orb_wtry.c")
        (work / "harness.c").write_text(_HARNESS)
        cmd = ["gcc", "-std=c11", "-O1", "-g", "-Wall", "-Wextra"]
        if strict:
            cmd.append("-Werror")
        if sanitizers:
            cmd += ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
        exe = work / exe_name
        cmd += ["-o", str(exe), str(work / "harness.c"), str(work / "orb_wtry.c"), "-I", str(work)]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        if r.returncode != 0:
            sys.stderr.write(r.stdout + r.stderr)
            raise RuntimeError("host build failed")
        return exe
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise


def run_case(exe, steps):
    """One process per case: the steps go in on stdin, and the transcript comes back.
    The fixture prints the INIT line at startup and the `init` verb prints one too, so
    out[k+1] answers steps[k]; line 0 is checked as the clean-start shape anyway."""
    p = subprocess.run([str(exe)], input="\n".join(s for s, _ in steps) + "\n",
                       capture_output=True, text=True, timeout=30)
    if p.returncode != 0:
        return [f"exit={p.returncode} {p.stderr.strip()[:200]}"]
    got = p.stdout.rstrip("\n").split("\n")
    bad = []
    if len(got) != len(steps) + 1:
        return [f"expected {len(steps)} answer lines, got {len(got)}: {got[:4]}..."]
    if got[0] != steps[0][1]:
        bad.append(f"startup line\n exp {steps[0][1]}\n got {got[0]}")
    for i, (inp, exp) in enumerate(steps):
        if got[i + 1] != exp:
            bad.append(f"[{inp}]\n exp {exp}\n got {got[i + 1]}")
    return bad


def run_suite(exe, verbose):
    fails, total = [], 0
    for name, steps in CASES:
        total += len(steps)
        bad = run_case(exe, steps)
        for b in bad:
            fails.append(f"CASE {name} {b}")
        if verbose and not bad:
            print(f"ok   {name}")
    return total, fails


# ---------------------------------------------------------------------------- glue lint
# The wiring cannot be host-run (FreeRTOS, the driver, the HTTP server), so it is checked as
# text, the way tools/host_scan_test.py does it — with one more power this suite has: the
# core here is testable, so a glue mutant only has to survive its own pin, and the pins are
# chosen as the strings a client or the next step could actually be broken by.
GLUE_PINS = (
    # the core ships: built, self-contained, and included by the glue that runs it
    (CMAKE, '"net/orb_wtry.c"', "orb_wtry.c in the build"),
    (CORE, '#include "orb_wtry.h"', "core includes its own header"),
    (GLUE, '#include "orb_wtry.h"', "glue includes the core"),
    # §2.4's literals, byte-exact: a client key-matching `wifi_trying` cannot survive a route
    # that says `wifi_retry`, and the 409's text is the words-table text or §3's promise dies
    (GLUE, '"{\\"error\\":\\"the orb is already trying a network; wait for its answer\\",'
           '\\"code\\":\\"wifi_trying\\"}"', "the exact 409 body"),
    (GLUE, '"{\\"error\\":\\"password rejected\\",\\"code\\":\\"pass_rejected\\"}"',
     "the exact 400 body"),
    # the running-orb join answer: trying, both names, and the limit in seconds
    (GLUE, '"{\\"state\\":\\"trying\\",\\"ssid\\":\\"%s\\",\\"from\\":\\"%s\\",\\"limit_s\\":%d}"',
     "the join answer of a running orb"),
    (WORDS, '"orb.err.pass_rejected": {"text": "password rejected"},', "the words row for pass_rejected"),
    (WORDS, '"orb.err.wifi_trying": {"text": "the orb is already trying a network; wait for its answer"},',
     "the words row for wifi_trying"),
    # the route row and its gate rows: §2.1 counts three copies, and all three move together
    (GLUE, '{ .uri = "/api/v1/wifi/try",  .method = HTTP_GET, .handler = h_wifi_try },',
     "the route-table row"),
    (AUTH, '{ "/api/v1/wifi/try",          ORB_AUTH_M_GET,  ORB_AUTH_WIFI },', "the gate row (C)"),
    (GOAUTH, '{"/api/v1/wifi/try", http.MethodGet, ClassWifi},', "the gate row (Go)"),
    (GATE, '("GET", "/api/v1/wifi/try"): "WIFI"', "the gate row (suite)"),
    (CONTRACT, '"/api/v1/wifi/try": true', "the contract's refused-while-absent row"),
    # the net task runs both halves of the machine's afterlife: the settle and the re-apply
    (GLUE, "case NET_CMD_WTRY_TICK:", "the tick case on the net task"),
    (GLUE, "case NET_CMD_WTRY_OLD:", "the old-network case on the net task"),
    # the ladder's hooks, with their arguments in order: a refusal is the try's news, and a
    # self-inflicted one is told so (`!refused` — the ladder's own flag spelled as a no)
    (GLUE, "orb_wtry_refused(&s_wtry, nm, !refused, wtry_now_ms())", "the refuse hook"),
    (GLUE, "orb_wtry_lease(&s_wtry, s_ip, wtry_now_ms())", "the lease hook"),
    (GLUE, "if (wd == ORB_WTRY_DO_COMMIT) {", "the lease answer decides"),
    (GLUE, "store_creds   = s_pend_valid;", "a committed try stores its pending pair"),
    (GLUE, "if (!try_running)\n            creds_commit(ssid, pass);",
     "the join's no-queue fallback commits only outside a try"),
    # §8's row: while a try runs the boot rescue does not arm — one clause, the whole hazard
    (GLUE, "&& !wtry_busy_now())", "the rescue gate on the try"),
    # §2.4: the scan door refuses before anything is armed or re-armed
    (GLUE, "if (wtry_busy_now()) return wtry_send_busy(req);", "the scan door refuses a try"),
    # serial §2.5: the busy answer, the pass answer, and the one-line state
    (GLUE, "PROV-NAK trying", "serial PROV refuses while a try runs"),
    (GLUE, 'ESP_LOGI(TAG, "PROV-NAK %s", cwhy[0] == \'s\' ? "ssid" : "pass");',
     "serial PROV refuses a pair the creds rule refuses (an empty pass is an open network)"),
    (GLUE, 'ESP_LOGI(TAG, "TRY-STATE %s", js)', "serial TRY serves the body"),
    # §2.3's read for wm-3: declared, implemented, and stubbed for the WiFi-less build
    (GLUEH, "bool orb_net_wifi_moved_take(char ip[16]);", "moved_take declared"),
    (GLUE, "bool orb_net_wifi_moved_take(char ip[16])", "moved_take implemented"),
    (GLUE, "bool orb_net_wifi_moved_take(char ip[16]) { if (ip) ip[0] = '\\0'; return false; }",
     "moved_take stubbed for the disabled build"),
    # the 30 s timer: armed from both doors, and cancelled the moment a lease answers
    (GLUE, 'arm_oneshot(s_wtry_timer, ORB_WTRY_LIMIT_MS / 1000, "wifi-try")', "the limit timer, armed twice"),
)


def _region(text, start, end):
    m = re.search(start, text)
    if not m:
        return None
    m2 = re.search(end, text[m.end():])
    return text[m.end(): m.end() + (m2.start() if m2 else len(text))]


def glass_word_checks(texts):
    """wm-3 §3.3: the glass's sentences exist twice on purpose — an owner edits
    `main/net/words.en.json`, the card is painted from the C copy in `orb_wtry.c` — and the
    only thing that keeps two copies level is a check that reads both, in both directions,
    byte for byte. The dial's face is the second half: it draws 0x20..0x7E and nothing else,
    so an em dash or a one-glyph ellipsis in these three rows is a card that paints boxes.
    The `{name}` shape is the third: `orb_wtry_word_fill` substitutes at that token, and a
    row that lost it would pair a dial with no name on it."""
    bad = []
    words = json.loads(texts[WORDS])
    js = {k: v.get("text", "") for k, v in words.items() if k.startswith("orb.glass.")}
    if not js:
        return ["words.en.json holds no orb.glass.* entry (wm-design §3.3)"]
    m = re.search(r"GLASS_WORDS\[\]\s*=\s*\{([\s\S]*?)\};", texts[CORE])
    if m is None:
        return ["orb_wtry.c holds no GLASS_WORDS table to keep level with the file"]
    cs = dict((k, t) for k, t in re.findall(r'\{\s*"([^"]+)"\s*,\s*"([^"]*)"\s*\}', m.group(1)))
    for k in sorted(set(js) - set(cs)):
        bad.append("orb.glass.%s is in the file with no C copy: the card cannot say it"
                   % k[len("orb.glass."):])
    for k in sorted(set(cs) - set(js)):
        bad.append("orb.glass.%s is a C row the file does not have (the file is the copy "
                   "an owner edits)" % k[len("orb.glass."):])
    for k in sorted(set(js) & set(cs)):
        if js[k] != cs[k]:
            bad.append("%s reads %r in the file and %r in the glass's table" % (k, js[k], cs[k]))
    for k, t in sorted(js.items()):
        if any(not (0x20 <= ord(c) <= 0x7E) for c in t):
            bad.append("%s is not printable ASCII: the dial's face cannot draw %r" % (k, t))
    note = js.get("orb.glass.paired-note")
    if note is None:
        bad.append("wm-design §3.2's note row (orb.glass.paired-note) is missing from the file")
    elif note.count("{name}") != 1:
        bad.append("orb.glass.paired-note carries %d {name} tokens, and §3.2 fills exactly one"
                   % note.count("{name}"))
    return bad


# v1.9.16 bench (CRASH 1/2): `***ERROR*** A stack overflow in task sys_evt`. on_wifi() and
# on_ip() are registered on the DEFAULT event loop, whose task has a stack of a few kB; the try's
# report (a 224-byte JSON buffer handed to ESP_LOGI) and the return to the stored network (an
# NVS read into a 65-byte buffer, then esp_wifi_set_config) ran there. Everything the two
# handlers can reach in orb_net.c is walked, and none of it may build the line, print it, touch
# NVS or the driver's config, or hold a local array wider than 64 bytes.
SYS_EVT_ROOTS = ("on_wifi", "on_ip")
SYS_EVT_FORBIDDEN = ("wtry_apply_old", "wtry_log", "wtry_log_owed", "orb_wtry_json", "nvs_open",
                     "nvs_get_str", "nvs_set_str", "net_apply_sta_config", "esp_wifi_set_config",
                     "orb_wtry_log_take")
SYS_EVT_ARRAY_MAX = 64


def _c_functions(text):
    code = re.sub(r"/\*[\s\S]*?\*/", "", text)
    code = re.sub(r"//[^\n]*", "", code)
    defs = {}
    # a definition starts at column 0 (the file's style); a `switch (...) {` inside one does not
    for m in re.finditer(r"^(?:static\s+)?(?:inline\s+)?[A-Za-z_][\w \t\*]*?\b(\w+)\s*\(([^;{)]*)\)\s*\{", code, re.M):
        if m.group(1) in ("if", "for", "while", "switch", "return", "sizeof"):
            continue
        i, d = m.end(), 1
        while d and i < len(code):
            d += (code[i] == "{") - (code[i] == "}")
            i += 1
        defs.setdefault(m.group(1), code[m.end():i])
    return defs


def sys_evt_checks(texts):
    bad = []
    defs = _c_functions(texts[GLUE])
    for r in SYS_EVT_ROOTS:
        if r not in defs:
            bad.append("sys_evt: %s not found in orb_net.c" % r)
    seen, todo = set(), list(SYS_EVT_ROOTS)
    while todo:
        f = todo.pop()
        if f in seen or f not in defs:
            continue
        seen.add(f)
        calls = set(re.findall(r"\b(\w+)\s*\(", defs[f]))
        for c in sorted(calls & set(SYS_EVT_FORBIDDEN)):
            bad.append("sys_evt: %s (reached from the event handlers) calls %s: that belongs on the net task" % (f, c))
        for name, width in re.findall(r"\b(?:char|uint8_t|int8_t|uint32_t|int)\s+(\w+)\s*\[\s*(\w+)\s*\]", defs[f]):
            n = int(width) if width.isdigit() else {"ORB_WTRY_JSON_CAP": 224, "NET_SSID_MAX": 32,
                                                    "NET_PASS_MAX": 64}.get(width, 10 ** 6)
            if n > SYS_EVT_ARRAY_MAX:
                bad.append("sys_evt: %s holds %s[%s] on the event loop's stack" % (f, name, width))
        todo.extend(calls)
    for pin, what in (("net_post(NET_CMD_WTRY_OLD, 0);", "the return is posted to the net task"),
                      ("case NET_CMD_WTRY_LOG:", "the net task prints the owed line"),
                      ("if (wlog) net_post(NET_CMD_WTRY_LOG, 0);", "the handlers post the owed line")):
        if pin not in texts[GLUE]:
            bad.append("sys_evt: %s (%r missing)" % (what, pin))
    return bad


def lint_checks(texts):
    """`texts` maps each pinned path to its text — the repo's for the suite, one file
    swapped for the glue mutants. Returns the complaints; empty means the wiring reads right."""
    bad = []
    for path, needle, what in GLUE_PINS:
        if needle not in texts[path]:
            bad.append(f"{what}: {needle!r} not in {path.name}")
    # the core must not reach for the platform: includes of its own, and nothing from IDF.
    if re.search(r'#include\s*[<"](esp|freertos|driver|lwip)', texts[CORE]):
        bad.append("orb_wtry.c includes something from the platform")
    # §2.4's order inside the join handler: the credential table answers BEFORE the timezone
    # and name parse, so a wrong network is never blamed on the clock.
    body = _region(texts[GLUE], r"static esp_err_t h_wifi_join\(httpd_req_t \*req\)\s*\{",
                   r"static esp_err_t h_wifi_scan\(httpd_req_t \*req\)")
    if body is None:
        bad.append("could not find h_wifi_join to order-check it")
    else:
        i_creds = body.find("orb_wtry_creds_why")
        i_tz = body.find("tz_reject_reason")
        if i_creds < 0:
            bad.append("h_wifi_join never consults the credential table")
        elif 0 <= i_tz < i_creds:
            bad.append("h_wifi_join checks the timezone before the credentials (§2.4 order)")
        if "wtry_busy_now()" not in body and "orb_wtry_busy(&s_wtry)" not in body:
            bad.append("h_wifi_join has no busy gate")
    # and inside the scan handler: the refusal comes before the `fresh` re-arm, so a try
    # never turns into a scan that looks like it failed.
    scan = _region(texts[GLUE], r"static esp_err_t h_wifi_scan\(httpd_req_t \*req\)\s*\{",
                   r"static esp_err_t h_wifi_try\(httpd_req_t \*req\)")
    if scan is None:
        bad.append("could not find h_wifi_scan")
    else:
        i_busy = scan.find("wtry_busy_now()")
        i_fresh = scan.find("const bool fresh")
        if i_busy < 0:
            bad.append("h_wifi_scan has no busy refusal")
        elif 0 <= i_fresh < i_busy:
            bad.append("h_wifi_scan re-arms a scan before refusing during a try")
    bad += return_creds_checks(texts)
    bad += glass_word_checks(texts)
    bad += sys_evt_checks(texts)
    bad += return_ap_checks(texts)
    bad += lease_nudge_checks(texts)
    return bad


# v1.9.16d F12 (bench D6 try 3): the return re-associated with the access point it had left, no
# lease came in 15 s, the watchdog dropped it, the ladder waited 5 s and joined the same access
# point again: 43.8 s from "returning" to "back". v1.9.16e (bench E7): the DHCP restart that
# followed never got a lease either; at NET_LEASE_NUDGE_S the association is now dropped and made
# again at once, and the watchdog's own drop reconnects in NET_LEASE_REDO_S.
def lease_nudge_checks(texts):
    bad = []
    g = texts[GLUE]
    if not re.search(r"#define NET_LEASE_NUDGE_S \d+", g) or \
            int(re.search(r"#define NET_LEASE_NUDGE_S (\d+)", g).group(1)) >= \
            int(re.search(r"#define NET_LEASE_WATCHDOG_S (\d+)", g).group(1)):
        bad.append("the lease nudge does not come before the watchdog's drop (F12)")
    conn = _region(g, r"case WIFI_EVENT_STA_CONNECTED:", r"case WIFI_EVENT_STA_DISCONNECTED:")
    if conn is None or 'arm_oneshot(s_nudge_timer, NET_LEASE_NUDGE_S, "lease nudge");' not in conn:
        bad.append("an association does not arm the lease nudge (F12)")
    # v1.9.16e F12 (bench E7 tries 2 and 4): the DHCP restart never got a lease; the nudge now
    # drops the association, marked like the watchdog's so its DISCONNECTED reconnects at once,
    # under lease_quick_drop_now()'s rule (the host_tz_test truth table), counting each drop.
    nud = _region(g, r"case NET_CMD_LEASE_NUDGE:", r"case NET_CMD_SERIAL:")
    if nud is None or not re.search(r"trying = s_wtry\.st == ORB_WTRY_TRYING;", nud) \
            or not re.search(r"if \(!lease_quick_drop_now\(s_associated, s_sta_up, prov_ap_idle\(s_provisioning, "
                             r"s_joining\),\s*trying, s_quick_drops\)\)\s*break;", nud) \
            or "esp_netif_dhcpc_" in nud \
            or not (0 <= nud.find("s_quick_drops++;") < nud.find("s_lease_dropped = true;")
                    < nud.find("esp_wifi_disconnect()")):
        bad.append("the early lease drop does not drop and rejoin at once, only while associated with no lease (F12)")
    disc = _region(g, r"case WIFI_EVENT_STA_DISCONNECTED: \{", r"case WIFI_EVENT_AP_START:")
    if disc is None or "esp_timer_stop(s_nudge_timer);" not in disc \
            or "sta_retry_after_s(refused, s_lease_dropped, s_ret_pin, attempt)" not in disc \
            or disc.find("sta_retry_after_s(") > disc.find("s_lease_dropped = false;") \
            or "arm_retry_after(delay);" not in disc:
        bad.append("a leave does not stop the nudge, spend the drop flag, or go to any access point at once (F12)")
    arm = _region(g, r"static void arm_retry_after\(uint32_t secs\)\s*\{", r"\n\}")
    if arm is None or "NET_LEASE_REDO_MS * 1000ULL" not in arm \
            or not re.search(r"#define NET_LEASE_REDO_MS (\d+)", g) \
            or not 50 <= int(re.search(r"#define NET_LEASE_REDO_MS (\d+)", g).group(1)) <= 500:
        bad.append("a retry 'at once' is not armed a fraction of a second out (F12)")
    ip = _region(g, r"static void on_ip\(void \*arg", r"\n\}")
    if ip is None or "esp_timer_stop(s_nudge_timer);" not in ip or "s_quick_drops = 0;" not in ip:
        bad.append("a lease does not stop the nudge or clear the early-drop count (F12)")
    for where, a, b in (("a join", r"case NET_CMD_JOIN:", r"case NET_CMD_STORE_CREDS:"),
                        ("the return", r"static void wtry_apply_old\(void\)\s*\{", r"static void wtry_timer_cb")):
        r = _region(g, a, b)
        if r is None or "s_quick_drops = 0;" not in r:
            bad.append(f"{where} does not clear the early-drop count (F12)")
    wd = _region(g, r"case NET_CMD_LEASE_WATCH:", r"case NET_CMD_LEASE_NUDGE:")
    if wd is None or wd.find("s_lease_dropped = true;") < 0 \
            or wd.find("s_lease_dropped = true;") > wd.find("esp_wifi_disconnect()"):
        bad.append("the watchdog's drop is not marked before it disconnects (F12)")
    return bad


# v1.9.16c F12 (bench C5 retry): the return re-applied GTROUTER2 with no access point named, the
# driver joined another node of the mesh, that association got no lease, and 18 s later the lease
# watchdog left it and the orb rejoined the node it had left: 45 s from Try to "back". The return
# now names the access point the join left (once), the ladder's next connect drops the name, and
# the stale "sta-retry" timer the return arms is stopped by the association like any ladder timer
# (it fired into the live association and stretched the watchdog's 15 s to 19).
def return_ap_checks(texts):
    bad = []
    g = texts[GLUE]
    conn = _region(g, r"case WIFI_EVENT_STA_CONNECTED:", r"case WIFI_EVENT_STA_DISCONNECTED:")
    if conn is None or not re.search(r"s_retry_pending = false;\s*esp_timer_stop\(s_retry_timer\);", conn) \
            or re.search(r"if \(s_retry_pending\)\s*\{\s*s_retry_pending = false;\s*esp_timer_stop", conn):
        bad.append("an association does not stop the retry timer unconditionally (F12)")
    join = _region(g, r"case NET_CMD_JOIN:", r"case NET_CMD_STORE_CREDS:")
    if join is None or not re.search(r"s_left_ok = false;\s*if \(s_sta_up\) \{\s*wifi_ap_record_t ap;\s*"
                                     r"if \(esp_wifi_sta_get_ap_info\(&ap\) == ESP_OK\) \{\s*"
                                     r"memcpy\(s_left_bssid, ap\.bssid", join) \
            or join.find("s_left_bssid") > join.find("net_apply_sta_config(m.ssid, m.pass)"):
        bad.append("a join does not record the access point it leaves before applying (F12)")
    ret = _region(g, r"static void wtry_apply_old\(void\)\s*\{", r"static void wtry_timer_cb")
    if ret is None or "at ? net_apply_sta_config_at(ssid, pass, s_left_bssid)" not in ret \
            or "s_left_ok = false;" not in ret:
        bad.append("the return does not ask the access point it left first, once (F12)")
    cn = _region(g, r"case NET_CMD_CONNECT:", r"case NET_CMD_JOIN:")
    if cn is None or not re.search(r"if \(s_ret_pin\) \{[\s\S]*?net_apply_sta_config\(ss, pw\)", cn) \
            or cn.find("if (s_ret_pin)") > cn.find("esp_wifi_connect()"):
        bad.append("the ladder's next connect does not drop the return's access point (F12)")
    bld = _region(g, r"static esp_err_t net_apply_sta_config_at\([^;{]*\)\s*\{", r"\n\}")
    if bld is None or "s_ret_pin = bssid != NULL;" not in bld or "wc.sta.bssid_set = true;" not in bld:
        bad.append("the config builder does not name the access point only when asked (F12)")
    return bad


# v1.9.16 bench round 2 (R2): a wrong password on GTROUTER2-IoT returned to the stored WPA3-SAE
# GTROUTER2 with an EMPTY passphrase, because the return read it with nvs_open() (the default
# `nvs` partition, where orb.net does not exist) instead of the `storage` partition boot reads.
# Empty pass = threshold OPEN = reason 210 on every retry, forever. The same holds whichever way
# the try went (WPA2 try -> WPA3 home, WPA3 try -> WPA2 home): the return is only right when it
# re-applies exactly what boot would, so both paths must go through one reader and the one
# config builder, and no orb.net read may ever leave the `storage` partition.
def return_creds_checks(texts):
    bad = []
    g = texts[GLUE]
    code = re.sub(r"/\*.*?\*/|//[^\n]*", "", g, flags=re.S)       # comments may name it
    if re.search(r"\bnvs_open\(", code):
        bad.append("orb_net.c calls nvs_open() (the default partition): orb.net lives on `storage`")
    helper = _region(g, r"static void stored_pass_read\(char \*pass, size_t cap\)\s*\{", r"\n\}")
    if helper is None or 'nvs_get_str(s_nvs, "pass"' not in helper:
        bad.append("stored_pass_read does not read \"pass\" through s_nvs (the storage handle)")
    ret = _region(g, r"static void wtry_apply_old\(void\)\s*\{", r"static void wtry_timer_cb")
    if ret is None:
        bad.append("could not find wtry_apply_old")
    else:
        if "stored_pass_read(pass" not in ret:
            bad.append("the return after a try does not read the stored pass the boot way")
        if 'nvs_get_str(s_nvs, "ssid"' not in ret:
            bad.append("the return after a try does not re-read the stored ssid")
        if "net_apply_sta_config(ssid, pass)" not in ret:
            bad.append("the return after a try does not use the boot's config builder")
    boot = _region(g, r'sz = sizeof\(ssid\); nvs_get_str\(s_nvs, "ssid", ssid, &sz\);',
                   r"s_sta_netif = esp_netif_create_default_wifi_sta")
    if boot is None or "stored_pass_read(pass, sizeof pass)" not in boot:
        bad.append("the boot join does not read the pass through stored_pass_read")
    # one builder for every station config: the threshold follows the pass, so WPA2 and WPA3
    # (SAE, which ranks above WPA2_PSK) are both reached from a stored pass, and an open network
    # only from an empty one.
    if "wc.sta.threshold.authmode = (pass && pass[0]) ? WIFI_AUTH_WPA2_PSK : WIFI_AUTH_OPEN;" not in g:
        bad.append("net_apply_sta_config's threshold no longer follows the pass")
    if len(re.findall(r"esp_wifi_set_config\(WIFI_IF_STA", g)) != 1:
        bad.append("a station config is written somewhere other than net_apply_sta_config")
    return bad


# ------------------------------------------------------------------------------ mutants
# Seven faults, one expression each. A fault that no case or pin notices means the suite
# has a hole exactly where the code changed — which is the only honest way to know the
# cases above are load-bearing and not decoration.
MUTANTS = [
    dict(name="M1 refusal_cap_off_by_one", where="core",
         old="    if (++t->refusals < (uint8_t)ORB_WTRY_REFUSALS) return ORB_WTRY_DO_NOTHING;",
         new="    if (++t->refusals <= (uint8_t)ORB_WTRY_REFUSALS) return ORB_WTRY_DO_NOTHING;"),
    dict(name="M2 self_inflicted_still_counts", where="core",
         old="    if (self_inflicted) return ORB_WTRY_DO_NOTHING;",
         new="    if (false) return ORB_WTRY_DO_NOTHING;"),
    dict(name="M3 limit_off_by_one_ms", where="core",
         old="    if (t->st != ORB_WTRY_TRYING || now - t->t0 < (int64_t)ORB_WTRY_LIMIT_MS)",
         new="    if (t->st != ORB_WTRY_TRYING || now - t->t0 <= (int64_t)ORB_WTRY_LIMIT_MS)"),
    dict(name="M4 owed_apply_served_twice", where="core",
         old="    t->old_owed = false;\n    t->old_applied = true;",
         new="    t->old_applied = true;"),
    # the glue faults cannot be executed on a desk, so their kill is the pin that exists to
    # catch precisely them — which is what a text check promises and what run_mutants checks.
    dict(name="G1 rescue_ignores_the_try", where="glue",
         old="&& !wtry_busy_now())", new="&& TRUE_busy_now())"),
    dict(name="G2 scan_joins_the_try", where="glue",
         old="if (wtry_busy_now()) return wtry_send_busy(req);",
         new="if (TRUE_busy_now()) return wtry_send_busy(req);"),
    dict(name="G3 the_409_renamed", where="glue",
         old='\\"code\\":\\"wifi_trying\\"}', new='\\"code\\":\\"wifi_typing\\"}'),
    # v1.9.16 bench (CRASH 1/2): the event loop's stack
    dict(name="M5 a_finished_try_owes_a_line_on_every_disconnect", where="core",
         old="    if (t->st != ORB_WTRY_TRYING) return ORB_WTRY_DO_NOTHING;\n    if (self_inflicted)",
         new="    t->gen++;\n    if (t->st != ORB_WTRY_TRYING) return ORB_WTRY_DO_NOTHING;\n    if (self_inflicted)"),
    dict(name="M6 the_line_taken_twice", where="core",
         old="    if (t->gen == t->logged) return false;\n    t->logged = t->gen;",
         new="    if (t->gen == t->logged) return false;"),
    dict(name="G5 the_return_runs_on_sys_evt", where="glue",
         old="if (wact == ORB_WTRY_DO_APPLY_OLD) net_post(NET_CMD_WTRY_OLD, 0);",
         new="if (wact == ORB_WTRY_DO_APPLY_OLD) wtry_apply_old();"),
    dict(name="G6 the_lease_prints_on_sys_evt", where="glue",
         old="        const bool wlog = orb_wtry_log_owed(&s_wtry);   /* sys_evt: ask, never print */",
         new="        const bool wlog = false; wtry_log(&s_wtry);"),
    # v1.9.16 bench round 2 (R2): the return re-applies the stored network with its real pass
    dict(name="G7 the_return_reads_the_default_partition", where="glue",
         old="    stored_pass_read(pass, sizeof pass);\n    {   /* the stored ssid too",
         new="    nvs_handle_t h; if (nvs_open(NET_NVS_NAMESPACE, NVS_READONLY, &h) == ESP_OK) nvs_close(h);\n    {   /* the stored ssid too"),
    dict(name="G8 the_helper_reads_another_handle", where="glue",
         old='    if (nvs_get_str(s_nvs, "pass", pass, &n) != ESP_OK) pass[0] = \'\\0\';',
         new='    if (nvs_get_str(s_other, "pass", pass, &n) != ESP_OK) pass[0] = \'\\0\';'),
    dict(name="G9 the_return_keeps_the_tries_ssid", where="glue",
         old='if (nvs_get_str(s_nvs, "ssid", st, &n) == ESP_OK && st[0]) strlcpy(ssid, st, sizeof ssid);',
         new='(void)st; (void)n;'),
    dict(name="G10 open_threshold_for_every_join", where="glue",
         old="wc.sta.threshold.authmode = (pass && pass[0]) ? WIFI_AUTH_WPA2_PSK : WIFI_AUTH_OPEN;",
         new="wc.sta.threshold.authmode = WIFI_AUTH_OPEN;"),
    dict(name="G11 F12_stale_ladder_timer_survives_association", where="glue",
         old="        s_retry_pending = false;\n        esp_timer_stop(s_retry_timer);",
         new="        if (s_retry_pending) {\n            s_retry_pending = false;\n            esp_timer_stop(s_retry_timer);\n        }"),
    dict(name="G12 F12_return_to_any_access_point", where="glue",
         old="const esp_err_t ae = at ? net_apply_sta_config_at(ssid, pass, s_left_bssid)",
         new="const esp_err_t ae = false ? net_apply_sta_config_at(ssid, pass, s_left_bssid)"),
    dict(name="G13 F12_pin_never_dropped", where="glue",
         old="            if (s_ret_pin) {\n",
         new="            if (false) {\n"),
    dict(name="G14 F12_no_lease_nudge", where="glue",
         old='        arm_oneshot(s_nudge_timer, NET_LEASE_NUDGE_S, "lease nudge");',
         new='        (void)0;'),
    dict(name="G15 F12_nudge_restarts_dhcp_again", where="glue",
         old="            s_lease_dropped = true;                  /* its DISCONNECTED reconnects at once */\n            if (esp_wifi_disconnect() != ESP_OK)",
         new="            (void)esp_netif_dhcpc_start(s_sta_netif);\n            if (false)"),
    dict(name="G17 F12_pinned_refusal_waits_the_ladder", where="glue",
         old="sta_retry_after_s(refused, s_lease_dropped, s_ret_pin, attempt);",
         new="sta_retry_after_s(refused, s_lease_dropped, false, attempt);"),
    dict(name="G18 F12_at_once_is_a_second", where="glue",
         old="        arm_retry_after(delay);",
         new="        arm_oneshot(s_retry_timer, delay ? delay : 1, \"retry\");"),
    dict(name="G19 F12_count_never_cleared_by_a_lease", where="glue",
         old="    s_quick_drops = 0;                           /* F12: the next stall gets its early drops */",
         new=""),
    dict(name="G20 F12_drop_count_not_counted", where="glue",
         old="            s_quick_drops++;\n",
         new=""),
    dict(name="G21 F12_early_drop_inside_a_try", where="glue",
         old="                    trying = s_wtry.st == ORB_WTRY_TRYING;",
         new="                    trying = false;"),
    dict(name="G16 F12_drop_not_marked", where="glue",
         old="            s_lease_dropped = true;                  /* F12",
         new="            (void)0;                  /* F12"),
    dict(name="G4 the_try_fallback_commits", where="glue",
         old="if (!try_running)\n            creds_commit(ssid, pass);",
         new="if (true)\n            creds_commit(ssid, pass);"),
]


def run_mutants(srcdir, work, verbose):
    survived = []
    texts = {p: p.read_text() for p in (CORE, GLUE, GLUEH, WORDS, AUTH, CMAKE, GATE, GOAUTH, CONTRACT)}
    for m in MUTANTS:
        if m["where"] == "core":
            md = work / m["name"]
            md.mkdir()
            src = CORE.read_text()
            if m["old"] not in src:
                print(f"MUTANT-STALE {m['name']}: the anchor moved; this fault can no longer be injected")
                survived.append(m["name"])
                continue
            (md / "orb_wtry.c").write_text(src.replace(m["old"], m["new"], 1))
            shutil.copy(HEAD, md / "orb_wtry.h")
            try:
                exe = build(md, strict=False, sanitizers=False)
                _, fails = run_suite(exe, False)
                killed = bool(fails)
            except (RuntimeError, subprocess.TimeoutExpired):
                killed = True                       # does not even compile: killed by gcc
            finally:
                if "exe" in locals():
                    shutil.rmtree(exe.parent, ignore_errors=True)
        else:
            path = GLUE                                  # every glue mutant lives in orb_net.c
            if m["old"] not in texts[path]:
                print(f"MUTANT-STALE {m['name']}: the anchor moved")
                survived.append(m["name"])
                continue
            mutated = dict(texts)
            mutated[path] = texts[path].replace(m["old"], m["new"], 1)
            killed = bool(lint_checks(mutated))     # the pin must notice the swap
        if verbose:
            print(f"{'killed' if killed else 'SURVIVED'} {m['name']} [{m['where']}]")
        if not killed:
            print(f"MUTANT SURVIVED: {m['name']} [{m['where']}] — the suite is blind here")
            survived.append(m["name"])
    return survived


def main():
    verbose = "-v" in sys.argv
    mutate = "--mutations" in sys.argv
    lint_only = "--lint-only" in sys.argv

    texts = {p: p.read_text() for p in (CORE, GLUE, GLUEH, WORDS, AUTH, CMAKE, GATE, GOAUTH, CONTRACT)}
    bad = lint_checks(texts)
    for b in bad:
        print(f"GLUE-LINT FAIL {b}")
    if lint_only:
        print(f"glue lint: {'FAILED: ' + str(len(bad)) + ' pins' if bad else 'PASSED: ' + str(len(GLUE_PINS)) + ' pins + 3 order checks'}")
        return 1 if bad else 0

    if mutate:
        work = Path(tempfile.mkdtemp(prefix="orb-wtry-mut-"))
        try:
            survived = run_mutants(CORE.parent, work, verbose)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        if survived:
            print(f"MUTATION TEST FAILED: {len(survived)}/{len(MUTANTS)} faults survive: {survived}")
            return 1
        print(f"MUTATION TEST PASSED: all {len(MUTANTS)} faults killed")
        return 0

    try:
        exe = build(CORE.parent)
    except RuntimeError as e:
        print(f"BUILD FAILED: {e}")
        return 1
    try:
        total, fails = run_suite(exe, verbose)
    finally:
        shutil.rmtree(exe.parent, ignore_errors=True)
    if fails or bad:
        for f in fails:
            print(f"FAIL {f}")
        print(f"WIFI-TRY HOST TEST FAILED: {len(fails)}/{total} case lines, {len(bad)} glue pins")
        return 1
    print(f"WIFI-TRY HOST TEST PASSED: {len(CASES)} cases, {total} lines, "
          f"{len(GLUE_PINS)} pins + 3 order checks + the glass's two word copies")
    return 0


if __name__ == "__main__":
    sys.exit(main())
