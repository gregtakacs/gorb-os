#!/usr/bin/env python3
"""BF1 §2 host suite: docs/specs/bf-v191-bench-fixes-firmware.md §9 step 2 — the scan's
decision core (main/net/orb_scan_core.c), compiled verbatim with gcc and driven on the bench's
own timeline. The first scan suite this firmware has had.

BF1 is the row where the first serial SCAN after an update's reboot answered nothing: the orb
was still joining its stored network, the driver refused the scan, the state went SCAN_BUSY
with no console line, and the early return in scan_boot_begin() dropped every SCAN after it
too. The hub read the silence as "no networks" and re-pushed for its whole budget. The rule the
fix is: **a serial SCAN always settles with a line**, and a scan the radio could not run is
deferred rather than dropped.

The core is pure C with the clock always passed in, so the whole bench case — a SCAN at boot
+100 ms, a refusal, a driver-aborted SCAN_DONE, the 2 s retry, the list — runs here with no
radio and no IDF. The glue (orb_net.c) keeps the driver calls, the record table and the log, and
is linted rather than compiled; the pins in the lints are what holds it to §2.

Coverage, §9 step 2's acceptance rows:

   A1.1  test_a1_1_scan_during_join_lands_after_retry, test_a1_2_rearm_busy_once,
         test_a1_3_disassoc_and_lease_free_the_wait
         A request while joining defers with PROVSCAN-BUSY printed once, and starts on the lease,
         on the disassociation, or at the 8 s — whichever comes first.
   A1.2  test_a1_2_no_restart_mid_scan, plus the re-arms inside test_a1_1 (FAILED), test_a1_3
         (BUSY) and test_a1_7 (READY): all three re-arm; SCANNING is a no-op with no second line.
   A1.3  test_a1_1_scan_during_join_lands_after_retry, test_wait_never_zero_while_pending
         A SCAN_DONE with status=1 6 s into the boot is retried once at +2 s; the second failure
         prints PROVSCAN-FAIL aborted.
   A1.4  test_a1_4_empty_early_retried_once
         0 records young and then 7: the retry's list is the only print — `END 7`, never an
         `END 0` before it. (The answer that retries prints nothing, which is what the WAIT
         carrying 2 s says.)
   A1.5  test_a1_5_empty_late_is_the_truth
         0 records 60 s into the boot is the truth and is printed at once; a failure that late is
         not retried either.
   A1.6  test_a1_4_timeout_prints_once, test_a1_6_late_done_frees
         No SCAN_DONE → PROVSCAN-FAIL timeout at 15 s, once; the late DONE that follows frees the
         list and says nothing, as does one for a scan nobody armed.
   A1.7  test_a1_7_burst_one_busy_one_ending, test_a1_1_50_lines_over_a_silent_join
         50 SCAN lines inside one second: one deferred start, at most one BUSY, one ending — and
         the 8 s runs from the first ask, so the burst cannot push it out.
   A1.8  --mutations: twelve broken rules, each of which turns the suite red. PROVSCAN-FAIL driver
         is pinned by test_refusal_paths.
   A1.9  bench, §9 step 4: needs hardware. See the as-built note in the spec.

The clock is microseconds of uptime, as esp_timer_get_time() answers it (orb_net.c reads it once
and passes it for both arguments — §2.2.4).

  python3 tools/host_scan_test.py             compile the fixture, run the cases, lint
  python3 tools/host_scan_test.py --mutations break each rule, require the suite to go red
"""
import os
import pathlib
import re
import subprocess
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parent.parent
CORE = REPO / "main/net/orb_scan_core.c"
HDR = REPO / "main/net/orb_scan_core.h"
GLUE = REPO / "main/net/orb_net.c"
CMAKE = REPO / "main/CMakeLists.txt"

ST = {"NONE": 0, "IDLE": 0, "SCANNING": 1, "READY": 2, "FAILED": 3, "BUSY": 4}
DO = {"NONE": 0, "START": 1, "WAIT": 2, "LIST": 3, "FREE": 4, "PRINT": 5}
LINE = {"": "", "BUSY": "PROVSCAN-BUSY", "TIMEOUT": "PROVSCAN-FAIL timeout",
        "ABORTED": "PROVSCAN-FAIL aborted", "DRIVER": "PROVSCAN-FAIL driver"}
SRC = {"C": 1, "P": 2, "CP": 3}          # ORB_SCAN_SRC_CONSOLE / _PAGE / both
EV = {"IP": 1, "DIS": 2}                 # ORB_SCAN_EV_GOT_IP / _DISASSOC

# A step is a tuple, and the last four fields are always what the answer must say: doing, the
# state to settle to (None = the core's -1, leave the caller's alone), the seconds to arm the
# one-shot for, and the line. Times are milliseconds of uptime.
#   ('req', src, state, joining, now, uptime, ...)   ('done', state, status, records, now, uptime, ...)
#   ('ev', kind, state, now, ...)                    ('tmr', state, now, ...)
#   ('ref', now, ...)  a scan_start that said ESP_ERR_WIFI_STATE
#   ('drv', now, ...)  any other scan_start or render failure
#   ('flg', deferred, pending, wants_console)        the words the doors read

# The fixture. The struct is public in the header, so the harness owns one and the cases can
# watch the words it answers with; the .c is the shipped file, compiled as is, with no defines and
# no copy of its internals.
_HARNESS = r'''
#include <stdio.h>
#include <string.h>
#include "core.h"

#define MS(x) ((int64_t)(x) * 1000)

static orb_scan_core_t g_core;
#define S() (&g_core)

/* Every answer prints the same four words, in this order, so a wrong one of them reads as a
 * diff on the line rather than a crash. */
static void show(const char *tag, orb_scan_ans_t a)
{
    printf("%s DO=%d ST=%d WAIT=%u LINE=%s\n", tag, a.doing, a.state, a.wait_s,
           a.line ? a.line : "");
    fflush(stdout);
}

static void show_flags(void)
{
    printf("FLG %s %s %s\n",
           orb_scan_core_deferred(S()) ? "DEFER" : "nodefer",
           orb_scan_core_pending(S()) ? "PEND" : "nopend",
           orb_scan_core_wants_console(S()) ? "WANT" : "nowant");
    fflush(stdout);
}

int main(void)
{
    orb_scan_core_init(S());
    printf("FLG nodefer nopend nowant\n");
    fflush(stdout);
    char ln[256];
    while (fgets(ln, sizeof ln, stdin) != NULL) {
        int a = 0, b = 0, c = 0;
        long long t = 0, u = 0;
        if (sscanf(ln, "req %d %d %d %lld %lld", &a, &b, &c, &t, &u) == 5)
            show("REQ", orb_scan_core_request(S(), a, b, c != 0, MS(t), MS(u)));
        else if (sscanf(ln, "done %d %d %d %lld %lld", &a, &b, &c, &t, &u) == 5)
            show("DONE", orb_scan_core_done(S(), a, b, c, MS(t), MS(u)));
        else if (sscanf(ln, "ev %d %d %lld", &a, &b, &t) == 3)
            show("EV", orb_scan_core_event(S(), a, b, MS(t)));
        else if (sscanf(ln, "tmr %d %lld", &a, &t) == 2)
            show("TMR", orb_scan_core_timer(S(), a, MS(t)));
        else if (sscanf(ln, "ref %lld", &t) == 1)
            show("REF", orb_scan_core_refused(S(), MS(t)));
        else if (sscanf(ln, "drv %lld", &t) == 1)
            show("DRV", orb_scan_core_driver_fail(S(), MS(t)));
        else if (!strncmp(ln, "flg", 3))
            show_flags();
    }
    return 0;
}
'''


def _render(step):
    """One case step: the line the fixture reads, and the transcript line it must answer. A flag
    word of None is a wildcard: the case names the words that carry the rule and skips the others."""
    v = step[0]
    if v == "flg":
        # The three words the doors read, as the fixture prints them: DEFER/nodefer, PEND/nopend,
        # WANT/nowant. None is a wildcard for the ones the case is not about.
        tok = {True: ("DEFER", "PEND", "WANT"), False: ("nodefer", "nopend", "nowant"),
               None: ("*", "*", "*")}
        return "flg", "FLG " + " ".join(tok[g][i] for i, g in enumerate(step[1:4]))
    a, w = step[1:], step[-4:]
    want_do, want_st, want_wait, want_line = w
    want = f"{v.upper()} DO={DO[want_do]} ST={ST[want_st] if want_st is not None else -1} " \
           f"WAIT={want_wait} LINE={LINE[want_line]}"
    fmt = {"req": "req %d %d %d %d %d", "done": "done %d %d %d %d %d", "ev": "ev %d %d %d",
           "tmr": "tmr %d %d", "ref": "ref %d", "drv": "drv %d"}[v]
    if v == "req":
        line = fmt % (SRC[a[0]], ST[a[1]], 1 if a[2] else 0, a[3], a[3])
    elif v == "done":
        line = fmt % (ST[a[0]], a[1], a[2], a[3], a[3])
    elif v == "ev":
        line = fmt % (EV[a[0]], ST[a[1]], a[2])
    else:
        line = fmt % ((ST[a[0]], a[1]) if v in ("tmr",) else (a[0],))
    return line, want


CASES = []          # filled by the @case decorator below


def case(fn):
    CASES.append(("test_" + fn.__name__, fn()))
    return fn


# ── The cases ──────────────────────────────────────────────────────────────────────────────
# The 15 s of §2.2.6 is armed by the ask, so it runs from the request, and the answer carries
# whatever deadline is soonest with what is LEFT of it: the numbers below follow from that, and a
# wait that was rounded down instead of up would settle a scan early (M10 kills it).
@case
def a1_1_scan_during_join_lands_after_retry():
    """A1.1, the bench's own row: a SCAN 100 ms into a boot that is joining. PROVSCAN-BUSY, the
    end of the join releases the wait, the driver aborts the scan once (its status now rides the
    post), the 2 s retry runs, and the second abort is said as PROVSCAN-FAIL aborted — never as an
    empty room. Then A1.2: a fresh SCAN in FAILED re-arms and this time the list lands (§2.2.3)."""
    return [
        ('req', 'C', 'IDLE', True, 100,    'PRINT', 'BUSY', 8, 'BUSY'),
        ('flg', True, True, True),
        ('ev', 'IP', 'BUSY', 500,          'START', 'SCANNING', 15),
        ('done', 'SCANNING', 1, 0, 6000,   'WAIT', None, 2),      # A1.3: aborted 6 s into the boot
        ('tmr', 'SCANNING', 8000,          'START', 'SCANNING', 8),
        ('done', 'SCANNING', 1, 0, 9000,   'PRINT', 'FAILED', 0, 'ABORTED'),
        ('flg', False, False, False),
        ('req', 'C', 'FAILED', False, 10000, 'START', 'SCANNING', 15),
        ('done', 'SCANNING', 0, 5, 11000,  'LIST', None, 0),
        ('flg', False, False, False),
    ]


@case
def a1_2_rearm_busy_once():
    """A1.2 and A1.7's first half: four SCAN lines inside the join's 8 s are one ask — one
    PROVSCAN-BUSY, and each answer carries the seconds left to the soonest deadline. The deferred
    ask starts on its own at the 8 s, an event mid-scan is left alone, and the ask that follows it
    in READY re-arms with a fresh 15 s."""
    return [
        ('req', 'C', 'IDLE', True, 0,      'PRINT', 'BUSY', 8, 'BUSY'),
        ('req', 'C', 'BUSY', True, 1000,   'WAIT', 'BUSY', 7),
        ('req', 'C', 'BUSY', True, 6500,   'WAIT', 'BUSY', 2),
        ('tmr', 'BUSY', 8000,              'START', 'SCANNING', 7),
        ('ev', 'IP', 'SCANNING', 8500,     'NONE', None, 0),
        ('done', 'SCANNING', 0, 3, 9000,   'LIST', None, 0),
        ('req', 'C', 'READY', False, 10000, 'START', 'SCANNING', 15),
        ('tmr', 'SCANNING', 12000,         'WAIT', None, 13),
        ('tmr', 'SCANNING', 25000,         'PRINT', 'FAILED', 0, 'TIMEOUT'),
        ('flg', False, False, False),
    ]


@case
def a1_2_no_restart_mid_scan():
    """A1.2's second half, and §2.2.3's reason for the no-op: eager re-pushes cannot stack scans on
    the one the air already holds. A request while SCANNING starts nothing and says nothing, and
    the deadline of the ask that is running is re-armed with what is left of it."""
    return [
        ('req', 'C', 'IDLE', False, 0,        'START', 'SCANNING', 15),
        ('req', 'C', 'SCANNING', False, 1000, 'WAIT', None, 14),
        ('req', 'P', 'SCANNING', False, 1200, 'WAIT', None, 14),
        ('tmr', 'SCANNING', 2000,             'WAIT', None, 13),
        ('done', 'SCANNING', 0, 1, 3000,      'LIST', None, 0),
        ('flg', False, False, False),
    ]


@case
def a1_3_disassoc_and_lease_free_the_wait():
    """A1.3: both endings of a join release a deferred scan — the refusal costs the same try as the
    lease, since the ladder's next connect is seconds away and a further refusal comes back through
    refused() rather than as silence. A page ask that defers gets no console line: it reads the
    state, and §2.2.7 turns its 409 into a scan that comes."""
    return [
        ('req', 'P', 'IDLE', True, 100,     'WAIT', 'BUSY', 8),
        ('flg', True, True, False),
        ('ev', 'DIS', 'BUSY', 200,          'START', 'SCANNING', 0),
        ('done', 'SCANNING', 0, 4, 900,     'LIST', None, 0),
        ('flg', False, False, False),
        ('req', 'C', 'IDLE', True, 1000,    'PRINT', 'BUSY', 8, 'BUSY'),
        ('ev', 'IP', 'BUSY', 1500,          'START', 'SCANNING', 15),
        ('done', 'SCANNING', 0, 2, 2000,    'LIST', None, 0),
        # A1.2 proper, with no join in the way: the same scan asked again from BUSY re-arms. The
        # early return that used to sit in scan_boot_begin is the line that lost every later scan of
        # the bench's first pass, and M12 puts it back.
        ('req', 'C', 'BUSY', False, 2500,    'START', 'SCANNING', 15),
        ('done', 'SCANNING', 0, 6, 3500,     'LIST', None, 0),
    ]


@case
def a1_4_timeout_prints_once():
    """A1.4, §2.2.6: a console ask whose scan never finishes gets PROVSCAN-FAIL timeout inside
    15 s, once, and the core is idle again — a SCAN after that is a fresh ask with a fresh 15 s,
    and the DONE that arrives late for the dead one is A1.6's silence."""
    return [
        ('req', 'C', 'IDLE', False, 0,      'START', 'SCANNING', 15),
        ('tmr', 'SCANNING', 7500,           'WAIT', None, 8),
        ('tmr', 'SCANNING', 15000,          'PRINT', 'FAILED', 0, 'TIMEOUT'),
        ('flg', False, False, False),
        ('tmr', 'FAILED', 16000,            'NONE', None, 0),
        ('done', 'FAILED', 0, 2, 17000,     'FREE', None, 0),
        ('req', 'C', 'FAILED', False, 18000, 'START', 'SCANNING', 15),
    ]


@case
def a1_4_empty_early_retried_once():
    """A1.4, §2.2.5: 0 records half a second into a scan of a 3 s-old boot is a radio that had not
    settled, not a room with no networks. The answer is a WAIT, which prints nothing — so the list
    the retry finds is the only PROVSCAN the console sees: `END 7`, never an `END 0` before it."""
    return [
        ('req', 'C', 'IDLE', False, 3000,     'START', 'SCANNING', 15),
        ('done', 'SCANNING', 0, 0, 3500,      'WAIT', None, 2),
        ('tmr', 'SCANNING', 5500,             'START', 'SCANNING', 13),
        ('done', 'SCANNING', 0, 7, 6000,      'LIST', None, 0),    # the caller prints END 7, once
        ('flg', False, False, False),
    ]


@case
def a1_5_empty_late_is_the_truth():
    """A1.5, §2.2.5's other half: past the first 20 s an empty list is a fact about the room, and it
    is printed at once — `END 0`, no 2 s of retry spent on it. A1.3's status retry is bounded the
    same way, which is what keeps a genuinely empty room from being retried forever."""
    return [
        ('req', 'C', 'IDLE', False, 60000,      'START', 'SCANNING', 15),
        ('done', 'SCANNING', 0, 0, 60500,       'LIST', None, 0),  # the caller prints END 0 at once
        ('req', 'C', 'READY', False, 61000,     'START', 'SCANNING', 15),
        ('done', 'SCANNING', 7, 0, 61500,       'PRINT', 'FAILED', 0, 'ABORTED'),   # no retry either
        ('flg', False, False, False),
    ]


@case
def a1_6_late_done_frees():
    """A1.6, §2.3: the SCAN_DONE that arrives after the ending — or for a scan nobody armed — frees
    the driver's list, says nothing, and changes no state. The leak and the lying line are one bug:
    without the drain the records sit in the internal pool until the next scan."""
    return [
        ('req', 'C', 'IDLE', False, 0,        'START', 'SCANNING', 15),
        ('tmr', 'SCANNING', 15000,            'PRINT', 'FAILED', 0, 'TIMEOUT'),
        ('done', 'FAILED', 0, 2, 30000,       'FREE', None, 0),
        ('flg', False, False, False),
        ('done', 'IDLE', 5, 0, 31000,         'FREE', None, 0),
        ('flg', False, False, False),
    ]


@case
def a1_7_burst_one_busy_one_ending():
    """A1.7: 50 SCAN lines inside one second are ONE scan. Six here: one PROVSCAN-BUSY (the latch,
    not one per line), and the 8 s measured from the FIRST ask — a later request must not push the
    deferral out, or an eager hub would defer the scan forever."""
    return [
        ('req', 'C', 'IDLE', True, 0,         'PRINT', 'BUSY', 8, 'BUSY'),
        ('req', 'C', 'BUSY', True, 200,       'WAIT', 'BUSY', 8),
        ('req', 'C', 'BUSY', True, 400,       'WAIT', 'BUSY', 8),
        ('req', 'C', 'BUSY', True, 600,       'WAIT', 'BUSY', 8),
        ('req', 'C', 'BUSY', True, 800,       'WAIT', 'BUSY', 8),
        ('req', 'P', 'BUSY', True, 1000,      'WAIT', 'BUSY', 7),
        ('tmr', 'BUSY', 8000,                 'START', 'SCANNING', 7),
        ('ev', 'IP', 'SCANNING', 8100,        'NONE', None, 0),
        ('done', 'SCANNING', 0, 5, 9000,      'LIST', None, 0),
        ('req', 'C', 'READY', False, 9500,    'START', 'SCANNING', 15),
        ('done', 'SCANNING', 0, 5, 10000,     'LIST', None, 0),
        ('flg', False, False, False),
    ]


@case
def a1_1_50_lines_over_a_silent_join():
    """The bench's burst proper: the hub's 50 SCANs land over a join, after a first scan already
    settled. One BUSY for the whole burst, one deferred start at its 8 s, one ending."""
    return [
        ('req', 'C', 'IDLE', False, 0,        'START', 'SCANNING', 15),
        ('done', 'SCANNING', 0, 2, 4000,      'LIST', None, 0),
    ] + [
        ('req', 'C', 'READY', True, 4100 + 20 * i,
         *(('PRINT', 'BUSY', 8, 'BUSY') if i == 0 else ('WAIT', 'BUSY', 8, '')))
        for i in range(50)
    ] + [
        ('tmr', 'BUSY', 12100,                'START', 'SCANNING', 7),
        ('done', 'SCANNING', 0, 9, 13000,     'LIST', None, 0),
        ('flg', False, False, False),
    ]


@case
def refusal_paths():
    """A1.8's third word, and the two halves of a refusal. A scan_start that answers anything but a
    state error is PROVSCAN-FAIL driver, once, and a broken driver is not retried. A state error
    keeps the console's wait going — the BUSY at most once per ask, the deferral measured from the
    refusal, and the 15 s still running out underneath it — while a page-only wait stops pretending:
    §2.1's silent 409 is honest for a phone whose Rescan is a fresh ask."""
    return [
        ('req', 'C', 'IDLE', False, 0,        'START', 'SCANNING', 15),
        ('ref', 1000,                        'PRINT', 'BUSY', 8, 'BUSY'),
        ('ref', 2000,                        'WAIT', 'BUSY', 8),
        ('tmr', 'BUSY', 9000,                 'WAIT', None, 1),
        ('tmr', 'BUSY', 10000,                'START', 'SCANNING', 5),
        ('tmr', 'SCANNING', 15000,            'PRINT', 'FAILED', 0, 'TIMEOUT'),
        # §2.2.6's one line per ask: the 15 s of the FIRST ask ran out under the deferrals, so the
        # driver dying afterwards adds no second line.
        ('drv', 16000,                       'NONE', 'FAILED', 0),
        ('flg', False, False, False),
        ('req', 'C', 'FAILED', False, 17000,  'START', 'SCANNING', 15),
        ('drv', 17500,                       'PRINT', 'FAILED', 0, 'DRIVER'),
        ('flg', False, False, False),
        ('req', 'P', 'IDLE', True, 20000,     'WAIT', 'BUSY', 8),
        ('ref', 20500,                       'NONE', 'BUSY', 0),
        ('flg', False, False, False),
        ('drv', 21000,                       'NONE', 'FAILED', 0),
        ('flg', False, False, False),
    ]


@case
def wait_never_zero_while_pending():
    """§2.2.2 and §2.2.6 together, as an invariant: a BUSY answer carries the 8 s, and a WAIT always
    carries at least a second — wait_s of 0 tells the glue to stop its one-shot, so a deadline with
    300 ms left on it would never fire. The core rounds up, and M10 (rounding down) dies here."""
    return [
        ('req', 'C', 'IDLE', True, 0,         'PRINT', 'BUSY', 8, 'BUSY'),
        ('tmr', 'BUSY', 300,                  'WAIT', None, 8),
        ('ev', 'IP', 'BUSY', 7500,            'START', 'SCANNING', 8),
        ('done', 'SCANNING', 5, 0, 7600,      'WAIT', None, 2),
        ('tmr', 'SCANNING', 7700,             'WAIT', None, 2),
    ]


# ── Building and running ───────────────────────────────────────────────────────────────────
def build(core_src=None, out_dir=None, strict=True):
    """Compile the shipped core (or a mutated copy of it) with the fixture. The header goes in
    twice — the file the .c includes, and the `core.h` the fixture includes — so the two agree by
    construction, and a mutant's header is the shipped one. A mutant builds without -Werror: it
    is judged by what it does, not by a warning."""
    d = out_dir or tempfile.mkdtemp(prefix="scan-")
    hdr = HDR.read_text()
    files = {"orb_scan_core.h": hdr, "core.h": hdr, "harness.c": _HARNESS,
             "orb_scan_core.c": core_src if core_src is not None else CORE.read_text()}
    for name, body in files.items():
        with open(os.path.join(d, name), "w") as f:
            f.write(body)
    exe = os.path.join(d, "scan")
    cmd = ["gcc", "-std=c11", "-O1", "-g", "-Wall", "-Wextra"] + (["-Werror"] if strict else []) + [
        "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
        "-o", exe, os.path.join(d, "harness.c"), os.path.join(d, "orb_scan_core.c")]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("COMPILE failed:\n" + r.stderr[-3000:])
    return exe


def run_case(exe, steps):
    """Feed one case to a fresh process: the transcript must match line for line, and the
    process must exit clean (a sanitizer report on any of them is a failure of the case)."""
    got, want = [], ["FLG nodefer nopend nowant"]     # the line the fixture prints after init
    for s in steps:
        line, exp = _render(s)
        want.append(exp)
    with subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True) as p:
        for s in steps:
            p.stdin.write(_render(s)[0] + "\n")
        try:
            p.stdin.close()
            out = p.stdout.read().splitlines()
            rc = p.wait(timeout=30)
        except Exception as e:                                    # noqa: BLE001 - reported below
            return [f"harness died: {e}"]
        got = out
    if rc != 0:
        return [f"harness exited {rc} (a sanitizer report?)"]
    if len(got) != len(want):
        return [f"printed {len(got)} lines, not {len(want)}: {got[-1:]}"]
    fails = []
    for i, (g, w) in enumerate(zip(got[1:], want[1:])):            # got[0]/want[0] are INIT
        if not re.fullmatch(w.replace("*", ".*"), g):
            fails.append(f"line {i + 2}: got {g!r}, want {w!r}")
    return fails


# A step is its verb, its arguments, and the four-field answer. The line of a step that must print
# nothing is the one field the cases are allowed to leave off, so pad it here rather than at 60
# call sites.
ARITY = {"req": 9, "done": 9, "ev": 8, "tmr": 7, "ref": 6, "drv": 6, "flg": 4}


def norm(step):
    n = ARITY[step[0]]
    if len(step) == n - 1:
        step = step + ("",)
    assert len(step) == n, step
    return step


def run_suite(exe):
    fails = []
    for name, steps in CASES:
        f = run_case(exe, [norm(s) for s in steps])
        fails += [f"{name}: {x}" for x in f]
    return fails


# ── Lints: the half that cannot be compiled here ───────────────────────────────────────────
# orb_net.c needs the IDF to build, so the glue is checked as text. These are the pins §2 names:
# the two enums mapping both ways, the verb and the collect keeping what §2.3 and the bench rows of
# 2026-10-15 depend on, and the answers being the only thing the glue acts on.
def lint_checks(files):
    out = []
    glue, hdr, core, cmake = files["glue"], files["hdr"], files["core"], files["cmake"]

    def ck(name, ok):
        if not ok:
            out.append(name)

    def body(sig):
        """A C function BODY of the glue: brace matching from the definition, which is the one
        occurrence of the signature that is followed by `{` rather than `;` — the forward
        declarations would otherwise lend out someone else's body."""
        i = -1
        while True:
            i = glue.find(sig, i + 1)
            if i < 0:
                return ""
            j = glue.find("{", i + len(sig))
            if j > 0 and not re.sub(r"\([^()]*\)", "", glue[i + len(sig):j]).strip():
                break             # only the parameter list between: this is the definition
        d = 0
        for k in range(j, min(len(glue), j + 40000)):
            if glue[k] == "{":
                d += 1
            elif glue[k] == "}":
                d -= 1
                if not d:
                    return glue[j:k + 1]
        return ""

    # The build has to compile the new file or none of this ships, and the core stays pure.
    ck("core not in the build", '"net/orb_scan_core.c"' in cmake)
    ck("core does not include its own header", '#include "orb_scan_core.h"' in core)
    ck("core pulls in the IDF", not re.search(r"#include\s+[<\"](esp_|freertos/|nvs)", core))
    ck("glue does not include the core", '#include "orb_scan_core.h"' in glue)

    # The two state machines, both directions: §2.2.1 keeps SCAN_* in orb_net.c and ORB_SCAN_ST_*
    # in the core, same values and same order. A renumbering on either side has to be caught here,
    # because a wrong mapping is a scan that reads as a state it is not.
    names = ["IDLE", "SCANNING", "READY", "FAILED", "BUSY"]
    h = re.search(r"enum \{ (ORB_SCAN_ST_IDLE[^}]*)\}", hdr)
    ck("core enum unreadable", bool(h))
    if h:
        items = re.findall(r"ORB_SCAN_ST_(\w+)", h.group(1))
        ck(f"core enum order {items}", items == names)
    gl, cg = body("static int scan_gl_state"), body("static int scan_core_state")
    for n in names:
        # IDLE is the fallback of both switches, which is the same mapping spelled `default:`.
        to_n, from_n = (f"case ORB_SCAN_ST_{n}:", f"case SCAN_{n}:")
        if n == "IDLE":
            to_n, from_n = "default:", "default:"
        ck(f"glue never maps to SCAN_{n}", to_n in gl and f"return SCAN_{n};" in gl)
        ck(f"glue never maps from SCAN_{n}", from_n in cg and f"return ORB_SCAN_ST_{n};" in cg)

    # The answers are the only way the glue acts: one function applies them, and the timer, the
    # state, the driver call and the line all go through it (§2.2.1).
    an = body("static void scan_answer")
    ck("scan_answer does not arm the one-shot the core asked for",
       "arm_oneshot(s_scan_timer, a.wait_s" in an)
    ck("scan_answer leaves a standing timer when nothing is pending",
       "esp_timer_stop(s_scan_timer)" in an)
    ck("scan_answer does not print the core's line", 'ESP_LOGI(TAG, "%s", a.line)' in an)
    ck("scan_answer does not apply the core's state", "scan_gl_state(a.state)" in an)
    ck("scan_answer sets a state of its own",
       "s_scan_state" not in an[:an.find("a.state >= 0")] if "a.state" in an else False)

    # §2.2.2's window: the latch is set where the boot's connect is armed, and cleared by both
    # endings of a join — which is also what frees a deferred scan, on the radio task.
    ck("no boot-connect latch", "s_boot_connect_live = s_boot_join" in glue)
    ck("the latch outlives the join", "s_boot_connect_live = false" in body("static void scan_join_over"))
    ck("the lease does not release the scan",
       "scan_join_over(ORB_SCAN_EV_GOT_IP)" in body("static void on_ip"))
    ck("a refusal does not release the scan",
       "scan_join_over(ORB_SCAN_EV_DISASSOC)" in body("static void on_wifi"))
    ck("the join the core is told about is not both joins",
       "s_joining || s_boot_connect_live" in body("static bool scan_joining"))
    ck("the release never reaches the radio task",
       "net_post(NET_CMD_SCAN_TICK, ev)" in body("static void scan_join_over"))

    # §2.2.4: the driver's status has to reach the core, and the post is the only way.
    ck("SCAN_DONE does not carry the driver's status",
       bool(re.search(r"net_post\(NET_CMD_SCAN_DONE, \(sd != NULL && sd->status",
                      body("static void on_wifi"))))
    ck("scan_collect never reads the status",
       "scan_core_state(), status" in body("static void scan_collect"))

    # §2.3 A1.6 and the 2026-10-15 row: the collect still drains a scan nobody owns, still mirrors
    # the list itself, and the console flag falls with the core's want bit rather than by hand.
    sc = body("static void scan_collect")
    ck("collect lost its not-SCANNING guard", "s_scan_state != SCAN_SCANNING" in sc)
    ck("collect no longer mirrors the list", '"PROVSCAN %d %d %u %d %s"' in sc
       and '"PROVSCAN-END %d"' in sc)
    ck("collect prints before the core answers",
       0 <= sc.find("orb_scan_core_done") < sc.find("PROVSCAN %d"))
    ck("collect frees the driver's list nowhere", "esp_wifi_clear_ap_list()" in sc
       or "esp_wifi_clear_ap_list()" in an)
    ck("the render failure is not the core's driver word",
       "orb_scan_core_driver_fail" in sc[sc.find("fail:"):] if "fail:" in sc else False)
    # The mirror block still spends the flag it printed for (that is 2026-10-15's rule), and the
    # sync is what covers the endings the mirror did not print.
    ck("the collect never syncs the mirror flag with the core", "scan_sync_console_want()" in sc)

    # §2.2.3, the regression itself: the armed starter must not early-return on BUSY (the line that
    # dropped every later scan), and the serial verb must still arm the mirror and post the armed
    # scan rather than the bare one (2026-10-15's fix, which the Go tests already pin).
    sb = body("static void scan_boot_begin")
    ck("the armed starter does not ask the core",
       "orb_scan_core_request(&s_scan_core, ORB_SCAN_SRC_CONSOLE" in sb)
    ck("the armed starter early-returns on BUSY again",
       not re.search(r"SCAN_BUSY\)?\s*\n?\s*return", sb))
    ck("the armed starter starts a scan itself",
       not ("scan_start_now()" in sb or "esp_wifi_scan_start" in sb))
    i = glue.find('if (vlen == 4 && !memcmp(line, "SCAN", 4))')
    verb = glue[i:glue.find("return true;", i)] if i > 0 else ""
    ck("the SCAN verb no longer arms the mirror", "s_serial_scan_wanted = true" in verb)
    ck("the SCAN verb posts the bare scan again", "net_post(NET_CMD_SCAN_BOOT, 0)" in verb)
    ck("the SCAN verb lost its ack line", 'ESP_LOGI(TAG, "SCAN-ARMED")' in verb)
    ck("the SCAN verb starts a scan on the reader's stack",
       "scan_begin()" not in verb and "h_wifi_scan" not in verb)

    # §2.2.7: a deferred page reads as the scan it is; a refused one still gets §2.1's 409.
    hws = body("static esp_err_t h_wifi_scan")
    arm = hws[hws.find("case SCAN_BUSY:"):hws.find('409 Conflict')]   # the comment says 409 too
    ck("a deferred BUSY is still the 409 dead end", "orb_scan_core_deferred(&s_scan_core)" in arm)
    ck("the deferred answer is not the scanning JSON the page polls",
       '{\\"status\\":\\"scanning\\"}' in arm)
    ck("the refused 409 literal changed",
       '\\"setup_busy\\", \\"detail\\":\\"association in progress\\"' in hws)
    ck("the page no longer asks the core",
       "orb_scan_core_request(&s_scan_core, ORB_SCAN_SRC_PAGE" in glue)

    # §1.1's table of lines, and the deadlines the spec names.
    for mac, val in (("ORB_SCAN_BUSY_S", "8"), ("ORB_SCAN_SETTLE_S", "15"),
                     ("ORB_SCAN_RETRY_S", "2"), ("ORB_SCAN_EARLY_S", "20")):
        ck(f"{mac} is not {val}", bool(re.search(rf"#define {mac}\s+{val}\b", hdr)))
    for lit in ("PROVSCAN-BUSY", "PROVSCAN-FAIL timeout", "PROVSCAN-FAIL aborted",
                "PROVSCAN-FAIL driver"):
        ck(f"{lit!r} is not a literal of the header", f'"{lit}"' in hdr)
    ck("the timeout and aborted endings never reach the state machine",
       "ORB_SCAN_LINE_TIMEOUT" in core and "ORB_SCAN_LINE_ABORTED" in core)
    return out


# ── A1.8: break each new rule on purpose, and require the suite to go red ──────────────────
# One anchor per rule §2 added, each unique in the shipped file. A mutant that does not compile,
# or that dies on the lints, counts as killed.
MUTANTS = [
    ("PROVSCAN-BUSY once per ask",
     "        if ((src & ORB_SCAN_SRC_CONSOLE) && !c->busy_printed) {\n            c->busy_printed = true;",
     "        if ((src & ORB_SCAN_SRC_CONSOLE)) {\n            c->busy_printed = true;"),
    ("the console's 15 s is armed",
     "        c->end_at_us = now_us + (int64_t)ORB_SCAN_SETTLE_S * US_S;   /* §2.2.6's 15 s */",
     "        c->end_at_us = 0;"),
    ("an empty list inside 20 s is retried",
     "    if (records == 0 && !c->retried_empty && early) {", "    if (false) {"),
    ("an aborted scan is retried once",
     "        if (!c->retried_status && early) {", "        if (false) {"),
    ("a request mid-scan is a no-op",
     "    if (state == ORB_SCAN_ST_SCANNING) {\n        /* A1.2", "    if (false) {\n        /* A1.2"),
    ("a late SCAN_DONE only frees",
     "        const orb_scan_ans_t a = { ORB_SCAN_DO_FREE, -1, next_wait_s(c, now_us), NULL };",
     "        const orb_scan_ans_t a = { ORB_SCAN_DO_LIST, -1, next_wait_s(c, now_us), NULL };"),
    ("a scan during a join is deferred",
     "    if (joining) {\n        /* §2.2.2", "    if (false && joining) {\n        /* §2.2.2"),
    ("a refused page wait is not left pending",
     "    c->deferred = false;\n    c->defer_until_us = 0;\n    c->want = 0;\n    return a;",
     "    c->deferred = false;\n    c->defer_until_us = 0;\n    return a;"),
    ("a disassociation releases the wait",
     "    if (ev != ORB_SCAN_EV_GOT_IP && ev != ORB_SCAN_EV_DISASSOC) return ans_none();",
     "    if (ev != ORB_SCAN_EV_GOT_IP) return ans_none();"),
    ("the one-shot is armed for the whole deadline",
     "    return (left <= 0) ? 1u : (uint32_t)((left + US_S - 1) / US_S);",
     "    return (left <= 0) ? 1u : (uint32_t)(left / US_S);"),
    ("the 8 s is measured from the first ask",
     "        if (c->defer_until_us <= now_us)", "        if (true)"),
    ("a request in BUSY re-arms",
     "    ask_fresh(c);\n    return start_now(c, now_us);\n}",
     "    if (state == ORB_SCAN_ST_BUSY) return ans_none();\n    ask_fresh(c);\n    return start_now(c, now_us);\n}"),
]


def run_mutants(files):
    """Each mutant must turn the suite red. A rule nobody can break is a rule nobody tests."""
    bad = []
    for name, old, new in MUTANTS:
        src = files["core"]
        if src.count(old) != 1:
            print(f"  MUTANT {name}: anchor not unique ({src.count(old)})")
            bad.append(name)
            continue
        mutated = src.replace(old, new)
        try:
            exe = build(mutated, strict=False)
        except RuntimeError:
            print(f"  mutant killed (no compile): {name}")
            continue
        try:
            fails = run_suite(exe) + lint_checks(files)
        except Exception:                                         # noqa: BLE001 - a dead harness dies
            print(f"  mutant killed (harness died): {name}")
            continue
        if fails:
            print(f"  mutant killed: {name}  [{fails[0][:90]}]")
        else:
            print(f"  MUTANT SURVIVED: {name}")
            bad.append(name)
    return bad


def main():
    files = {"core": CORE.read_text(), "hdr": HDR.read_text(), "glue": GLUE.read_text(),
             "cmake": CMAKE.read_text()}
    try:
        exe = build()
    except RuntimeError as e:
        print(e)
        return 1
    fails = run_suite(exe) + lint_checks(files)
    for f in fails:
        print("FAIL", f)
    if fails:
        print(f"host_scan_test: {len(fails)} FAILED")
        return 1
    print(f"host_scan_test: all {len(CASES)} cases and the glue lints pass")
    if "--mutations" in sys.argv:
        bad = run_mutants(files)
        if bad:
            print(f"host_scan_test: {len(bad)} mutant(s) survived: {', '.join(bad)}")
            return 1
        print(f"host_scan_test: all {len(MUTANTS)} mutants killed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
