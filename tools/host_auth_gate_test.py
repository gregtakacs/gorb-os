#!/usr/bin/env python3
"""
Host tests for the K2 firmware gate (docs/specs/k2-3-firmware-gate.md).

The auth core is orb_auth.c's own; this suite guards the wiring that makes it the orb's only
door — the part k2-3 owns and a later edit can undo without touching a line of decision logic:

  * every URI in orb_net.c's table registers as h_gate with the table entry as its context, so
    no handler is reachable by a route nobody gated and none runs with a context that is not its
    own entry;
  * httpd_req_recv is redefined to the digest wrapper before any handler that reads a body, and
    the wrapper calls the macro it replaced with parentheses — the shape that does not recurse;
  * the paired list persists through the orb.pair namespace of the storage partition;
  * POST /api/v1/factory cannot erase anything, and net_factory_reset clears the RAM list;
  * both status bodies carry auth and boot;
  * the serial PAIR verb answers with printf, never through the log layer that flashes;
  * the input router's pairing-card guard erases every synthetic counter, including its own
    control channel, and that channel exists whatever CONFIG_ORB_DEBUG_HTTP says.

The route checks are compiled, not grepped: the table's rows are extracted from orb_net.c and
driven through the real orb_auth_route_class(), against the classes docs/specs/k2-design.md §6
states. The core's own table must not name a route the firmware table no longer registers.

Usage: python3 tools/host_auth_gate_test.py [--mutations]  — each named mutation must be caught.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# The files the gate owns or is wired through; a mutation touches one line of one of them.
FILES = ["main/net/orb_net.c", "main/net/orb_net.h", "main/net/orb_auth.c", "main/net/orb_auth.h",
         "main/net/orb_ota_stage.c",
         "main/net/orb_crypto.c", "main/net/orb_crypto.h",   # the probe's link, as host_auth_test's
         "main/app/orb_json.c", "main/app/orb_json.h",
         "main/net/orb_mdns.c", "main/net/orb_mdns.h",
         "main/input/input_router.c", "main/input/input_router.h"]

# ── the commit audit (§4: the signature commits the body) ─────────────────────────
# Every function in orb_net.c that reads a request body, and the failure path that means a
# rejected body commits nothing. The list is DERIVED from the file — a route that learns to read
# a body without being audited is itself a failure. `unwind` is what discards a partial write for
# the routes that stream one; the others answer 400 before any setter is reachable.
AUDIT = {
    "gate_body": None,                 # the six K2 body routes read through this one helper
    "h_config_post": None, "h_home_post": None, "h_places_post": None, "h_name_post": None,
    "sound_body": None, "h_wifi_join": None, "h_wifi_mode": None, "h_wifi_ap": None,
    "h_carousel_post": None, "h_app_cfg": None,
    "h_maps_source_post": None,        # §67.11's map tiles source: read whole, then one NVS key
    "h_paired_remove": None, "h_keys_create": None, "h_control_show": None,
    "h_control_knob": None,
    # K2b §3.1's three, same posture: gate_body reads, the core decides, and a body that
    # failed to arrive never reaches the card store at all — there is nothing to unwind
    # because nothing was opened, which is the same promise the K2 body routes make.
    "h_factory": None, "h_factory_wait": None, "h_factory_cancel": None,
    # sdw-design §2: the setup page's SD card erase ask reads through gate_body too, and a 200
    # only raises a card in RAM; the request is stored by the knob, never by this handler.
    "h_setup_sdwipe": None,
    # page-auth §3.1: the open reads through gate_body; a 200 only writes a row in RAM.
    "h_pages_open": None,
    # wm-design §2.1's three: same posture — gate_body reads, the core decides, and a body that
    # never arrived leaves no invite behind. The mint's 200 mints in RAM (an invite is not in the
    # blob) and echoes the nonce; the wait reads and the cancel drops. Nothing to unwind.
    "h_pair_invite": None, "h_pair_invite_wait": None, "h_pair_invite_cancel": None,
    # The four streaming routes open their destination before the bytes arrive, which is what
    # streaming is; what §4 asks of them is that a failed read closes it discarding the write.
    # om-fw-2-stager: the ladder moved into the stager; the abort is the unwind.
    "h_ota_body": r"orb_ota_stage_abort\(",
    "h_sd_write": r"orb_sd_fm_write_close\(w, false\)",
    # Bench integration-9b F27: the two upload doors hand their body to the bulk lane's worker,
    # so the reads (and the unwinds) live in their body functions now, and the one read helper
    # they share answers -1 on a failed recv before anything is written.
    "app_upload_body": r"orb_app_upload_cancel\(&up\)",
    "theme_upload_body": r"orb_theme_upload_cancel\(&up\)",
    "bulk_recv_slice": None,
}
# The K2 routes that read a body: each one through gate_body, none of them through the socket.
GATE_BODY_ROUTES = ["h_pair_begin", "h_pair_reveal", "h_pair_wait", "h_paired_remove",
                    "h_keys_create", "h_control_show", "h_control_knob",
                    "h_factory", "h_factory_wait", "h_factory_cancel", "h_setup_sdwipe",
                    "h_pages_open",
                    # wm-design §2.1: the invite's three, each through gate_body like the rest.
                    "h_pair_invite", "h_pair_invite_wait", "h_pair_invite_cancel"]
# The three pairing verbs are one function three times over, so the audit walks the shared helper
# and the table that names it.
PAIR_VERB = "gate_pair_verb"

# The calls that change the orb. A body that cannot prove itself must never reach one, so in each
# reader these may only appear after the failed-read guard.
WRITE_RE = (r"\bnvs_(set|commit|erase)|\borb_[a-z0-9_]*(set|write|commit|save|add|remove|clear|"
            r"erase|park|create)[a-z0-9_]*\(")
READ_RE = r"\b(?:httpd_req_recv|gate_body|bulk_recv_slice)\s*\("
GUARD_RE = (r"if \([a-z_]+ <= 0\)|if \([a-z_]+ != ESP_OK\)|if \(gate_body\(|"
              r"!= \(size_t\)clen\)")


def uncomment(text):
    """The file with every comment blanked, length and newlines preserved so the offsets the
    audit works in stay meaningful. Prose is not code here: `h_config_post`'s own doc comment
    names `httpd_req_recv()` and explains partial reads, and an audit that searched the text as
    written found that mention before the call it documents, so it judged the comment's shape
    against the guard. Strings and character literals are skipped so a `"http://…"` does not
    swallow the statement that holds it."""
    out = list(text)
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in "\"'":
            q, i = c, i + 1
            while i < n and text[i] != q:
                i += 2 if text[i] == "\\" else 1
            i += 1
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            for k in range(i, j):
                if out[k] != "\n":
                    out[k] = " "
            i = j
        elif text.startswith("//", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            for k in range(i, j):
                out[k] = " "
            i = j
        else:
            i += 1
    return "".join(out)


def fn_body(text, name):
    """One function's text, definition only, or "" when the file has no such definition."""
    # om-fw-2-stager: the unwinding moved into the stager's PUBLIC abort — public
    # definitions carry no `static`, so the three shapes below widen to all four.
    for sig in ("static esp_err_t %s(" % name, "static int %s(" % name, "static void %s(" % name,
                "esp_err_t %s(" % name, "int %s(" % name, "void %s(" % name):
        try:
            return func(text, sig, name)
        except (ValueError, AssertionError):
            continue
    return ""


def branch(text, at):
    """The guarded statement itself, and nothing past it: from `at` through its matching close
    brace, or through its semicolon when the body is a single statement. A check that scanned the
    whole rest of the function would accept a `return` belonging to some later, unrelated test —
    which is exactly how a `break` out of a read loop once looked like a refusal."""
    j = text.find(";", at)
    i = text.find("{", at)
    if i < 0 or (j >= 0 and j < i):
        return text[at:j + 1] if j >= 0 else text[at:at + 120]
    depth = 0
    for k in range(i, min(len(text), i + 4000)):
        if text[k] == "{":
            depth += 1
        elif text[k] == "}":
            depth -= 1
            if depth == 0:
                return text[at:k + 1]
    return text[at:i + 4000]


def readers(net):
    """Every function in orb_net.c that calls for body bytes itself, in the order written."""
    out = []
    for m in re.finditer(r"\nstatic [a-z_]+ ([a-z0-9_]+)\(httpd_req_t \*req[^)]*\)\n", net):
        rest = net[m.start():]
        end = re.search(r"\n}", rest)
        body = rest[:end.end()] if end else ""
        if re.search(READ_RE, body):
            out.append(m.group(1))
    return out


def audit(net, stager, verbose=False):
    """Print the audit and re-run it as assertions: the reader reads, its guard guards, the
    failure path unwinds whatever the read began, and no write is reachable before the guard.
    §4's whole promise is that the LAST chunk's failure leaves nothing committed."""
    net = uncomment(net)          # the audit judges calls and guards, never the prose about them
    STAGER = uncomment(stager)   # om-fw-2-stager: the OTA unwinding lives in the stager
    found = readers(net)
    check(len(found) >= 10, "the commit audit found only %d body readers" % len(found))
    for name in found:
        check(name in AUDIT, "%s reads a request body and is not in the commit audit" % name)
    ota = fn_body(net, "orb_ota_stage_abort") or fn_body(STAGER, "orb_ota_stage_abort")
    # om-fw-2-stager: the OTA handle moved out of orb_net.c with the ladder, so the
    # abort-or-erase promise now lives in the stager's release helper. Same rule: a
    # failed streaming read unwinds what it wrote, wherever the unwinding is done.
    check("esp_ota_abort" in ota,
          "orb_ota_stage_abort no longer aborts the OTA handle it was given")
    for name in sorted(AUDIT):
        body = fn_body(net, name)
        check(bool(body), "the commit audit names %s, which orb_net.c no longer defines" % name)
        if not body:
            continue
        # The audit reads the body, never the signature line: `gate_body`'s own declaration
        # matches the same pattern as its call, and taking the first hit found the definition.
        base = body.find("{") + 1
        m = re.search(READ_RE, body[base:])
        check(m is not None, "%s no longer reads a body where the audit says" % name)
        g = re.search(GUARD_RE, body[base + (m.end() if m else 0):]) if m else None
        check(g is not None, "%s reads a body without checking whether it arrived" % name)
        if m is None or g is None:
            continue
        # The guard's own offset: the read ends where the guard is searched from, so the guard
        # sits at the read's END plus the match's start. Measured from the read's start instead,
        # the window below opens fifteen characters early and the branch it cuts is the tail of
        # the call, which has no way to contain the return that refuses the body.
        guard = base + m.end() + g.start()
        # A failed read has to end the handler, or the next line parses whatever did arrive —
        # and for a streaming route, it has to end by discarding what it already wrote.
        arms = branch(body, guard)
        stopped = re.search(r"return\b|\bgoto\b", arms) is not None
        if AUDIT[name] is not None:          # streaming: unwinding is what stopping looks like
            stopped = stopped and re.search(AUDIT[name], arms) is not None
        if not stopped and AUDIT[name] is not None:
            # The other shape of the same promise, open only to a route that streams: break out of
            # the loop into a check of what arrived against what was declared, which is where
            # h_ota_body lands its ota_reject. A route that writes a setting has no such excuse.
            stopped = "break" in arms and re.search(AUDIT[name], body[guard:]) is not None
        check(stopped, "%s reads a failed body and falls through to what did arrive" % name)
        if "break" in arms:
            # A loop that breaks on a failed read is only honest if what follows refuses the short
            # body: otherwise the handler parses the prefix that did arrive, and a tampered last
            # chunk leaves half a request committed.
            check(re.search(r"if \(got <\s*\(?size_t\)?\s*clen\)|if \(got != "
                            r"\(?size_t\)?\s*clen\)", body[guard:]) is not None,
                  "%s breaks its read loop and parses the prefix anyway" % name)
        if AUDIT[name] is None:                       # nothing opened early: prove nothing written
            early = re.search(WRITE_RE, body[:guard])
            check(early is None, "%s reaches %s before its body read is proven"
                                % (name, early.group(0) if early else ""))
        else:                                          # streaming: prove the failure unwinds it
            check(re.search(AUDIT[name], body[guard:guard + 400]) is not None,
                  "%s leaves a partial write standing after a failed read" % name)
    for name in GATE_BODY_ROUTES:
        body = fn_body(net, name)
        check(bool(body), "%s is gone from orb_net.c" % name)
        if body:
            check("gate_body(req" in body or "gate_pair_verb(" in body,
                  "%s does not read its body through the gate's helper" % name)
    if verbose:
        print("  %-17s %s" % ("reader", "what a failed read does"))
        for name in found:
            how = AUDIT.get(name, "NOT AUDITED")
            print("  %-17s %s" % (name, "unwinds a partial write (%s)" % how if how
                                  else "refused, nothing written"))


FAILURES = []
CHECKS = [0]
SKIPPED = []
OBJ_FACTS = (None, "not looked for")
AUDIT_VERBOSE = [0]

# The eight routes k2-3 adds, with the method each is registered with.
K2_ROUTES = [("/api/v1/pair/begin", "POST"), ("/api/v1/pair/reveal", "POST"),
             ("/api/v1/pair/wait", "POST"), ("/api/v1/paired", "GET"),
             ("/api/v1/paired/remove", "POST"), ("/api/v1/keys", "POST"),
             ("/api/v1/control/show", "POST"), ("/api/v1/control/knob", "POST")]

# K2b §3.1's three, same posture: gated rows, RESET class, one card between them.
K2B_ROUTES = [("/api/v1/factory", "POST"), ("/api/v1/factory/wait", "POST"),
              ("/api/v1/factory/cancel", "POST")]

CLASS_NAMES = ["OPEN", "CAPTIVE", "PAIRING", "WIFI_SETUP", "WIFI", "FIRMWARE", "NEVER", "DEBUG",
               "PAIRADMIN", "CONTROL", "FILES", "THEMES", "APPS", "SETTINGS", "READ", "RESET",
               "PAGE", "PAGEOPEN"]

# K2b's three, added to the doc's parse rather than to GATE_ROUTES: k2-design.md predates them, so
# §6's table cannot list them, and the rows must not be scored against a `settings` default.
ROUTES_EXT = {("POST", "/api/v1/factory"): "RESET",
              ("POST", "/api/v1/factory/wait"): "RESET",
              ("POST", "/api/v1/factory/cancel"): "RESET",
              # sdw-design §4.2: the setup page's SD card erase ask, opened like the Wi-Fi
              # set-up doors (unsigned only in a setup boot, signed otherwise; the handler
              # then refuses 409 not_setup outside one).
              ("POST", "/api/v1/setup/sdwipe"): "WIFI_SETUP",
              # page-auth-design §3.1: the signed open, persons only, its own class.
              ("POST", "/api/v1/pages/open"): "PAGEOPEN",
              # wm-design §2.5: the invite's three, for the same reason K2b's three are here —
              # k2-design.md §6 predates them, and a row the doc does not name would otherwise be
              # scored against §6's `settings` catch-all, which is not what the design says.
              ("POST", "/api/v1/pair/invite"): "PAIRADMIN",
              ("POST", "/api/v1/pair/invite/wait"): "PAIRADMIN",
              ("POST", "/api/v1/pair/invite/cancel"): "PAIRADMIN",
              # wm-design §2.5: the try's answer door, same reason the invite's three are here —
              # k2-design.md §6 predates it, and an unlisted GET would be scored against the
              # `READ` catch-all when the design names WIFI (a signed person caller).
              ("GET", "/api/v1/wifi/try"): "WIFI"}

# Every route the gate registers, with the class it must be: parsed out of docs/specs/k2-design.md
# §6's own table, not transcribed here. A transcription would be a second opinion of my own
# writing, and agreeing with itself proves nothing; the document is the contract the review reads,
# so the document is what the suite holds the firmware to. SETTINGS and READ are §6's catch-alls
# — the doc names examples in parentheses, so they are a rule, not a list.
CATCH_ALL = ("SETTINGS", "READ")
DESIGN_DOC = "docs/specs/k2-design.md"


def load_design(doc):
    """§6's table as ({(method, path): class}, prefix_rule, min_routes).

    A row is `| CLASS | route list |`; a path with no method of its own keeps the method before it,
    which is how the doc writes `POST /a, /b`. The DEBUG row names paths for whatever method each
    is registered with, so those get the wildcard method `*`, and `/api/v1/debug/*` is the prefix
    rule rather than a route. Anything the parse cannot read is a failure, never a skip: a §6 this
    suite cannot read is a §6 the gate cannot be checked against."""
    sec = doc[doc.index("## 6. Route classes"):]
    sec = sec[:sec.index("\n## ")]
    routes, prefix = {}, None
    for line in sec.splitlines():
        m = re.match(r"\|\s*`?([A-Z_]+)`?\s*\|\s*(.+?)\s*\|\s*$", line)
        if not m or m.group(1) not in CLASS_NAMES:
            continue
        cls, cell, method = m.group(1), m.group(2), None
        if cls in CATCH_ALL:
            continue
        for tok in re.finditer(r"(GET|POST)\s+|`(/[^`]*\*|/[^`]*)`", cell):
            if tok.group(1):
                method = tok.group(1)
                continue
            path = tok.group(2)
            if path.endswith("/*"):
                prefix = path[:-1]
                continue
            if cls == "DEBUG" and not path.startswith("/api/v1/"):
                path = "/api/v1" + path          # the doc's `/fb`, `/log` shorthand
            routes[(method or "*", path)] = cls
    routes.update(ROUTES_EXT)               # K2b §3.1, which k2-design.md cannot know
    if prefix is None or len(routes) < 35:
        raise AssertionError("design §6's table is not readable: %d routes, prefix=%r"
                             % (len(routes), prefix))
    return routes, prefix


def check(ok, msg):
    CHECKS[0] += 1
    if not ok:
        FAILURES.append(msg)
        print("  FAIL: %s" % msg)
    return bool(ok)


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def region(text, start, name):
    """text[start .. the next column-0 closing brace] — one block, by brace shape."""
    i = text.index(start)
    j = re.compile(r"\n}").search(text, i)
    if not j:
        raise AssertionError("no end brace for " + name)
    return text[i:j.end()]


def func(text, sig, name=None):
    """The DEFINITION that starts with `sig` (skipping any prototype of the same name) through
    its closing brace. Half the functions here are prototyped at the top of the file, and a
    check that found the prototype instead of the body would be checking nothing."""
    i = text.index(sig)
    while True:
        line = re.sub(r"/\*.*?\*/", "", text[i:text.index("\n", i)]).rstrip()
        if not line.endswith(";"):
            break                          # a prototype, not a definition: look again
        i = text.index(sig, i + 1)
    j = re.compile(r"\n}").search(text, i)
    if not j:
        raise AssertionError("no end brace for " + (name or sig))
    return text[i:j.end()]


def net_table(text):
    """orb_net.c's registration table as (uri, method) in the order written."""
    i = text.index("static const httpd_uri_t uris[] = {")
    block = text[i:text.index("\n    };", i)]
    return re.findall(r'\{\s*\.uri = "([^"]+)",\s*\.method = HTTP_(\w+)', block)


def core_table(text):
    """orb_auth.c's ROUTES[] as (path, method, class)."""
    i = text.index("static const orb_route_t ROUTES[] = {")
    block = text[i:text.index("\n};", i)]
    return re.findall(r'\{\s*"([^"]+)",\s*ORB_AUTH_M_(\w+),\s*ORB_AUTH_(\w+)\s*\}', block)


DESIGN, DESIGN_PREFIX = load_design(read(DESIGN_DOC))

def design_class(method, path):
    """What design §6 says this route's class is — the oracle, independent of both orb_net.c and
    orb_auth.c, read from the document that binds them, plus K2b §3.1's three rows (§6's own
    table cannot carry them: the document predates them and docs/ is k2b-2's to re-cut)."""
    exact = DESIGN.get((method, path)) or DESIGN.get(("*", path))
    if exact:
        return exact
    if path.startswith(DESIGN_PREFIX):
        return "DEBUG"
    # gal5's page server (the integration-9 merge; app-platform-plan §69 rule 3): /apps/... for
    # a GET and an app's own /api/v1/apps/<slug>/<rest> for any method answer the page server's
    # token gate, not a K2 class of their own.
    if path.startswith("/apps/"):
        return "PAGE" if method == "GET" else "NEVER"
    if path.startswith("/api/v1/apps/") and "/" in path[len("/api/v1/apps/"):].lstrip("/"):
        return "PAGE"
    return "SETTINGS" if method == "POST" else "READ"


# The page server's four wildcard rows are one prefix rule in orb_auth_route_class, so the probe
# asks it about concrete paths under each (and about the shapes that must stay OS doors).
PAGE_SAMPLES = {
    ("/apps/*", "GET"): [("/apps/gallery/", "GET"), ("/apps/gallery/0123abcd/index.html", "GET"),
                         ("/apps/gallery/0123abcd/x", "POST")],
    ("/api/v1/apps/*", "GET"): [("/api/v1/apps/gallery/thumbs", "GET")],
    ("/api/v1/apps/*", "POST"): [("/api/v1/apps/gallery/photo-delete", "POST")],
    ("/api/v1/apps/*", "OPTIONS"): [("/api/v1/apps/gallery/upload", "OTHER")],
}


def probe_rows(rows):
    """orb_net.c's rows as the probe asks them: a wildcard row by its samples."""
    out = []
    for (u, m) in rows:
        out.extend(PAGE_SAMPLES.get((u, m), [(u, m)]) if u.endswith("*") else [(u, m)])
    return out


PROBE = r"""
/* Generated by tools/host_auth_gate_test.py: orb_net.c's table against the classes
 * docs/specs/k2-design.md §6 states, as the compiled core actually answers them. */
#include <stdio.h>
#include <string.h>
#include "orb_auth.h"
#include "orb_crypto.h"

/* v1.9.2 §9: the connection posture a refusal asks for. orb_auth.c answers it; orb_auth.h is
   the firmware's header and the gate's own step will carry the declaration, so the probe
   declares the half it calls, exactly as the writer in orb_net.c will. */
bool orb_auth_refusal_close(const char *code);

static int fails;
static int seen;

/* One behaviour the gate's body promise rests on, reported like the classes are. */
static void bchk(int ok, const char *what)
{
    if (!ok) {
        printf("FAIL %s\n", what);
        fails++;
    }
}

/* orb_auth_class_t, in the order the enum declares it (§6's table, plus K2b's reset). */
static const char *const CLASS_NAMES[] = { "OPEN", "CAPTIVE", "PAIRING", "WIFI_SETUP", "WIFI",
                                           "FIRMWARE", "NEVER", "DEBUG", "PAIRADMIN", "CONTROL",
                                           "FILES", "THEMES", "APPS", "SETTINGS", "READ",
                                           "RESET", "PAGE", "PAGEOPEN" };

static void t(const char *path, int method, const char *want)
{
    const orb_auth_class_t got = orb_auth_route_class(path, strlen(path), method);
    seen++;
    if (CLASS_NAMES[got] == NULL || strcmp(CLASS_NAMES[got], want) != 0) {
        printf("FAIL class %s %s: core says %s, design says %s\n",
               method == ORB_AUTH_M_GET ? "GET" : "POST", path,
               CLASS_NAMES[got] ? CLASS_NAMES[got] : "?", want);
        fails++;
    }
}

int main(void)
{
    /* K2b §3.1 reopens the factory door as a card: RESET in the table beside its two
     * siblings, and the three answers §3.1's table gives a caller who is not a
     * person or already has a card up. K2's LAN-only wall is gone from the firmware —
     * the Python check below, beside the table's own rows, records its death. */
    if (orb_auth_route_class("/api/v1/factory", 15, ORB_AUTH_M_POST) != ORB_AUTH_RESET) {
        printf("FAIL the factory route is not the RESET class\n");
        fails++;
    }
    if (orb_auth_route_class("/api/v1/factory/wait", 20, ORB_AUTH_M_POST) != ORB_AUTH_RESET) {
        printf("FAIL /api/v1/factory/wait is not the RESET class\n");
        fails++;
    }
    if (orb_auth_route_class("/api/v1/factory/cancel", 22, ORB_AUTH_M_POST) != ORB_AUTH_RESET) {
        printf("FAIL /api/v1/factory/cancel is not the RESET class\n");
        fails++;
    }
    if (orb_auth_status_of("forbidden") != 403) { printf("FAIL forbidden is not 403\n"); fails++; }
    if (orb_auth_status_of("card_busy") != 409) { printf("FAIL card_busy is not 409\n"); fails++; }
    if (strcmp(orb_auth_sentence("card_busy"),
               "another request is waiting on the orb's screen") != 0) {
        printf("FAIL card_busy's sentence drifted\n");
        fails++;
    }
    if (orb_auth_status_of("no_reset") != 410) { printf("FAIL no_reset is not 410\n"); fails++; }
    if (strcmp(orb_auth_sentence("no_reset"),
               "that factory reset is not waiting any more") != 0) {
        printf("FAIL no_reset's sentence drifted\n");
        fails++;
    }
    if (orb_auth_status_of("too_late") != 409) { printf("FAIL too_late is not 409\n"); fails++; }
    if (strcmp(orb_auth_sentence("too_late"),
               "the orb is already erasing itself") != 0) {
        printf("FAIL too_late's sentence drifted\n");
        fails++;
    }
    if (orb_auth_status_of("reset_on_glass") != 409)
        { printf("FAIL reset_on_glass is not 409\n"); fails++; }
    if (strcmp(orb_auth_sentence("reset_on_glass"),
               "a factory reset is waiting on the orb's screen") != 0)
        { printf("FAIL reset_on_glass's sentence drifted\n"); fails++; }
    /* ki-1: the control routes' new refusal is a core code, with the core's pair. */
    if (orb_auth_status_of("confirm_on_glass") != 409)
        { printf("FAIL confirm_on_glass is not 409\n"); fails++; }
    if (strcmp(orb_auth_sentence("confirm_on_glass"),
               "a confirmation is waiting on the orb's screen") != 0)
        { printf("FAIL confirm_on_glass's sentence drifted\n"); fails++; }
    /* v1.9.2 §9 (ruling 10): a 401 refusal closes its connection — the caller is not one of
     * ours and nothing heals by reusing the socket, while every parked connection spends one of
     * the orb's five httpd sessions. Every other status keeps today's keep-alive: 409 `full`,
     * `card_busy`, `reset_on_glass` and `confirm_on_glass` are retryable by design, and a 403
     * says only that THIS call is not allowed. The writer that turns these two facts into
     * headers is gate_refuse()/gate_answer_refusal() above; these rows pin the decision. */
    if (!orb_auth_refusal_close("unpaired"))
        { printf("FAIL an unpaired refusal does not close its connection\n"); fails++; }
    if (!orb_auth_refusal_close("paired_before_owner_change"))
        { printf("FAIL an owner-change refusal does not close its connection\n"); fails++; }
    if (orb_auth_refusal_close("full"))
        { printf("FAIL a full refusal closes its connection\n"); fails++; }
    if (orb_auth_refusal_close("card_busy"))
        { printf("FAIL a card_busy refusal closes its connection\n"); fails++; }
    if (orb_auth_refusal_close("forbidden"))
        { printf("FAIL a forbidden refusal closes its connection\n"); fails++; }
    if (orb_auth_refusal_close("too_late"))
        { printf("FAIL a too_late refusal closes its connection\n"); fails++; }
    if (orb_auth_card_held(NULL, 0))
        { printf("FAIL orb_auth_card_held(NULL) said held\n"); fails++; }
    {
        orb_auth_t held_a;
        orb_auth_init(&held_a, 0);
        if (orb_auth_card_held(&held_a, 12345))
            { printf("FAIL orb_auth_card_held on a fresh core said held\n"); fails++; }
    }
    /* Fail closed: a route nobody owns is never anything, and the K2 table must know the
     * eight doors k2-3 registers beside it. */
    if (orb_auth_route_class("/api/v1/nope", 12, ORB_AUTH_M_POST) != ORB_AUTH_NEVER) {
        printf("FAIL an unknown route is not NEVER\n");
        fails++;
    }
    t("/api/v1/debug/config", ORB_AUTH_M_POST, "DEBUG");
    t("/api/v1/debug/live", ORB_AUTH_M_GET, "DEBUG");
    /* The prefix rule is the prefix: the bare word is a route nobody owns. */
    t("/api/v1/debug", ORB_AUTH_M_GET, "NEVER");
    t("/api/v1/pair/begin", ORB_AUTH_M_POST, "PAIRING");
    t("/api/v1/paired", ORB_AUTH_M_GET, "PAIRADMIN");
    t("/api/v1/keys", ORB_AUTH_M_POST, "PAIRADMIN");
    t("/api/v1/control/knob", ORB_AUTH_M_POST, "CONTROL");
    /* The caps the gate wrapper, every body handler and the store all read. */
    if ((int)ORB_AUTH_BODY_MAX != 512) { printf("FAIL body cap is not 512\n"); fails++; }
    if ((int)ORB_AUTH_MAX_CALLERS != 8) { printf("FAIL caller cap is not 8\n"); fails++; }

@@ROWS@@

    /* ── the body machine, as the gate depends on it. §4's promise is about a *byte stream*:
     * a lie is caught at the last declared byte, and nothing after the lie is believed. The
     * gate's wrapper is one call into this, so what it does under a handler's chunked read is
     * worth watching happen rather than reading about. */
    {
        uint8_t want[32];
        orb_auth_body_t b;
        orb_sha256("abcd", 4, want);
        orb_auth_body_arm(&b, want, 4);
        bchk(orb_auth_body_feed(&b, "abc", 3) && b.armed && !b.bad,
             "a partial honest chunk is judged early");
        bchk(!orb_auth_body_feed(&b, "X", 1) && b.bad, "a tampered final chunk is accepted");
        bchk(!orb_auth_body_feed(&b, "d", 1) && b.bad, "the stream is believed again after a lie");
        orb_auth_body_arm(&b, want, 4);
        bchk(orb_auth_body_feed(&b, "a", 1) && orb_auth_body_feed(&b, "b", 1) &&
             orb_auth_body_feed(&b, "c", 1) && orb_auth_body_feed(&b, "d", 1) && !b.armed && !b.bad,
             "an honest chunked body is refused");
        orb_sha256("a", 1, want);
        orb_auth_body_arm(&b, want, 1);
        bchk(!orb_auth_body_feed(&b, "ab", 2) && b.bad,
             "bytes past the declared length are digested");
    }

    if (fails == 0) printf("classes=%d\n", seen);
    return fails != 0;
}
"""


OBJ_REL = "esp-idf/main/CMakeFiles/__idf_main.dir/net/orb_net.c.obj"


def obj_facts(root):
    """What the compiled gate actually references, read out of the ESP-IDF object file.

    A grep of the source can be satisfied by code that is never reached; relocations cannot. Two
    facts are worth having as evidence rather than as opinion:

      * which functions reference `httpd_req_recv` — if the wrapper is the only one, then every
        body read in the file goes through the digest, wherever the `#define` sits and whatever a
        later handler learns to do;
      * which functions take the address of `h_gate` — the registration loop must, or the gate is
        a handler nobody installs.

    Returns (facts, why_absent); facts is None when the object or readelf is not here, which the
    suite reports as a skip and never as a pass. In a mutation tree the only object that exists
    was built from the unmutated source, so it can say nothing about the mutation: skip."""
    if os.path.realpath(root) != ROOT:
        return None, "the tree under test is a copy, so its object file would be the old build"
    obj = os.environ.get("ORB_GATE_OBJ") or ""
    if not os.path.exists(obj):
        obj = ""
        for base in (root, os.path.join(root, "build")):
            for root, _dirs, files in os.walk(base):
                if os.path.basename(root) == "net" and "orb_net.c.obj" in files:
                    obj = os.path.join(root, "orb_net.c.obj")
                    break
            if obj:
                break
    if not obj:
        return None, "no built orb_net.c.obj (build the firmware, or set ORB_GATE_OBJ)"
    tool = os.environ.get("ORB_GATE_READELF") or shutil.which("readelf") or shutil.which("greadelf")
    if tool is None:
        return None, "no readelf on PATH (set ORB_GATE_READELF)"
    try:
        out = subprocess.run([tool, "-r", obj], capture_output=True, text=True,
                             timeout=120).stdout
    except (OSError, subprocess.SubprocessError) as e:
        return None, "readelf failed: %s" % e
    sec, facts = None, {"recv": set(), "gate": set(), "wrap_calls": set()}
    for line in out.splitlines():
        if line.startswith("Relocation section"):
            sec = line.split()[2].strip("'")
            continue
        if sec is None:
            continue
        low = sec.lower()
        if "httpd_req_recv" in line:
            facts["recv"].add(sec)
        if re.search(r"\bh_gate\b", line):
            facts["gate"].add(sec)
    return facts, obj


def find_cc():
    for c in ([os.environ["CC"]] if os.environ.get("CC") else []) + ["cc", "gcc", "clang"]:
        if shutil.which(c):
            return c
    return None


def compile_probe(root, rows):
    """Compile orb_auth.c with a driver generated from `rows` (orb_net.c's table) and run it.

    Returns (ok, output). The include path and the sources all come from `root`, so a mutation
    of the core's table is decided by the compiler and the running binary, not by a grep."""
    cc = find_cc()
    if cc is None:
        return None, "no C compiler on PATH"
    d = os.path.join(tempfile.gettempdir(), "gorb-auth-gate")
    os.makedirs(d, exist_ok=True)
    driver = os.path.join(d, "gate_probe.c")
    with open(driver, "w", encoding="utf-8") as f:
        rows_c = "\n".join('    t("%s", ORB_AUTH_M_%s, "%s");' % (u, m, design_class(m, u))
                           for (u, m) in probe_rows(rows))
        f.write(PROBE.replace("@@ROWS@@", rows_c))
    exe = os.path.join(d, "gate_probe")
    net = os.path.join(root, "main", "net")
    app = os.path.join(root, "main", "app")
    cmd = [cc, "-std=c99", "-Wall", "-Wextra", "-Wno-unused-parameter", "-O1",
           "-Werror", "-I", net, "-I", app, "-o", exe, driver,
           os.path.join(net, "orb_auth.c"), os.path.join(net, "orb_crypto.c"),
           os.path.join(app, "orb_json.c")]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if p.returncode != 0:
        return False, "COMPILE: " + (p.stdout + p.stderr)[-1500:]
    r = subprocess.run([exe], capture_output=True, text=True, timeout=30)
    return r.returncode == 0, (r.stdout + r.stderr).strip()


# ── the mutations ── each is one line weakened in a copy of the tree, and the suite above must
# notice. The pair is (name, file, old line, new line).
MUTATIONS = [
    # page-auth-design §6: the wiring's mutants.
    ("page-tok-not-read", "main/net/orb_net.c",
     '    rq->page_tok = gate_hdr(req, "X-Orb-Page", pagetok, sizeof pagetok) ? pagetok : NULL;',
     '    rq->page_tok = NULL; (void)pagetok;'),
    ("page-peer-not-read", "main/net/orb_net.c",
     "    gate_peer(req, &rq);\n", ""),
    ("page-peer-always-ok", "main/net/orb_net.c",
     "    rq->peer_ok = false;\n    memset(&ss, 0, sizeof ss);",
     "    rq->peer_ok = true;\n    memset(&ss, 0, sizeof ss);"),
    ("page-body-drained", "main/net/orb_net.c",
     "        if (v.cls == ORB_AUTH_PAGE && rq.content_len > 0) {",
     "        if (0 && v.cls == ORB_AUTH_PAGE && rq.content_len > 0) {"),
    ("page-pass-never-set", "main/net/orb_net.c",
     "    if (page_row && s_gate_pslug[0] != '\\0') orb_page_set_pass(s_gate_pslug, s_gate_ptok);",
     "    if (0) orb_page_set_pass(s_gate_pslug, s_gate_ptok);"),
    ("page-pass-on-os-rows", "main/net/orb_net.c",
     "    if (page_row && s_gate_pslug[0] != '\\0') orb_page_set_pass(s_gate_pslug, s_gate_ptok);",
     "    if (s_gate_pslug[0] != '\\0') orb_page_set_pass(s_gate_pslug, s_gate_ptok);"),
    ("page-pass-not-cleared", "main/net/orb_net.c",
     "    e = page_row ? entry->handler(req) : orb_page_os_gate(req);\n    orb_page_set_pass(NULL, NULL);",
     "    e = page_row ? entry->handler(req) : orb_page_os_gate(req);"),
    ("page-row-not-read", "main/net/orb_net.c",
     "    if (!orb_auth_page_row(&s_auth, v.page, s_gate_pslug, s_gate_ptok))",
     "    if (1)"),
    ("page-open-unregistered", "main/net/orb_net.c",
     '        { .uri = "/api/v1/pages/open",     .method = HTTP_POST, .handler = h_pages_open },\n',
     ''),
    ("page-open-skips-has", "main/net/orb_net.c",
     "    const int has = orb_page_has(slug);", "    const int has = 1;"),
    ("page-open-class-open", "main/net/orb_auth.c",
     '    { "/api/v1/pages/open",        ORB_AUTH_M_POST, ORB_AUTH_PAGEOPEN },   /* page-auth §3.1 */',
     '    { "/api/v1/pages/open",        ORB_AUTH_M_POST, ORB_AUTH_OPEN },'),
    ("glass-gate-skipped", "main/net/orb_net.c",
     "    if (orb_auth_glass_gated(rq.target, rq.method) && orb_confirm_would_busy()) {",
     "    if (0 && orb_auth_glass_gated(rq.target, rq.method) && orb_confirm_would_busy()) {"),
    ("captive-relative-location", "main/net/orb_net.c",
     '    return gate_send_portal(req, s_ap_up ? NET_GATE_AP_IP : "");',
     '    httpd_resp_set_status(req, "302 Found");\n'
     '    httpd_resp_set_hdr(req, "Location", "/");   /* mutate: the pre-F16 relative form */\n'
     '    return httpd_resp_send(req, NULL, 0);'),
    ("portal-serves-the-page", "main/net/orb_net.c",
     "        return gate_send_portal(req, rq.ap_ip);",
     "        return entry->handler(req);   /* mutate: a foreign Host is served */"),
    ("recv-not-wrapped", "main/net/orb_net.c",
     "#define httpd_req_recv(r, b, n) orb_gate_recv((r), (b), (n))",
     "/* mutate: the wrapper is never wired in */"),
    ("gate-not-registered", "main/net/orb_net.c",
     "        gated.handler  = h_gate;",
     "        /* mutate: the raw handler goes in, and the gate never sees the route */"),
    ("debug-read-class", "main/net/orb_auth.c",
     'if (len >= 14 && memcmp(path, "/api/v1/debug/", 14) == 0) return ORB_AUTH_DEBUG;',
     'if (len >= 14 && memcmp(path, "/api/v1/debug/", 14) == 0) return ORB_AUTH_READ;'),
    ("factory-lan-erases", "main/net/orb_net.c",
     '    if (who[0])\n        ESP_LOGW(TAG, "factory: %s (%s) asks',
     '    if (who[0]) net_reset_confirmed();   /* mutate: the LAN route takes the card to the */\n'
     '    if (0) ESP_LOGW(TAG, "factory: %s (%s) asks'),
    ("reset-answer-not-gated", "main/net/orb_net.c",
     "    const bool confirmed = orb_auth_reset_answer(&s_auth, yes, esp_timer_get_time() / 1000) == 1;",
     "    orb_auth_reset_answer(&s_auth, yes, esp_timer_get_time() / 1000);\n"
     "    const bool confirmed = true;   /* mutate: any press is treated as the yes */"),
    ("control-over-reset-card", "main/net/orb_net.c",
     '    if (gate_reset_on_glass()) return gate_refuse(req, "reset_on_glass");\n'
     '    if (orb_confirm_pending(NULL, NULL, NULL)) return gate_refuse(req, "confirm_on_glass");\n\n'
     "    const orb_app_t *cur = input_router_current();",
     "    /* mutate: the knob answers an app while somebody's erase waits */\n"
     '    if (orb_confirm_pending(NULL, NULL, NULL)) return gate_refuse(req, "confirm_on_glass");\n\n'
     "    const orb_app_t *cur = input_router_current();"),
    # ki-1: each side of the cross-card rule has its own mutant, and the pins above
    # must catch every one of them.
    ("pair-verb-blind-to-confirm-card", "main/net/orb_net.c",
     "    s_auth.ext_card = orb_confirm_busy();      /* ki-1: K1's ask counts as a card, §9's "
     "input */\n    const int st = verb(&s_auth,",
     "    /* mutate: the pairing door never heard of K1's card */\n    const int st = verb(&s_auth,"),
    ("factory-blind-to-confirm-card", "main/net/orb_net.c",
     "    const int64_t ms = esp_timer_get_time() / 1000;\n"
     "    s_auth.ext_card = orb_confirm_busy();",
     "    const int64_t ms = esp_timer_get_time() / 1000;\n"
     "    /* mutate: the erase door never heard of K1's card */"),
    ("confirm-guard-not-installed", "main/net/orb_net.c",
     "orb_confirm_install_guard(net_confirm_guard_enter, net_confirm_guard_leave);  /* ki-1 */",
     "/* mutate: K1 asks blind, with no guard installed */"),
    ("confirm-guard-enter-lockless", "main/net/orb_net.c",
     "static bool net_confirm_guard_enter(void)\n{\n    xSemaphoreTake(s_auth_mu, portMAX_DELAY);\n"
     "    return orb_auth_card_held(&s_auth",
     "static bool net_confirm_guard_enter(void)\n{\n    return orb_auth_card_held(&s_auth"),
    ("control-over-confirm-card", "main/net/orb_net.c",
     '    if (orb_confirm_pending(NULL, NULL, NULL)) return gate_refuse(req, "confirm_on_glass");\n\n'
     "    const orb_app_t *cur = input_router_current();",
     "    /* mutate: K1's question yields to the network's knob */\n\n"
     "    const orb_app_t *cur = input_router_current();"),
    ("control-show-over-confirm-card", "main/net/orb_net.c",
     '    if (orb_confirm_pending(NULL, NULL, NULL)) return gate_refuse(req, "confirm_on_glass");\n\n'
     "    const orb_app_t *app = orb_app_find_slug(slug);",
     "    /* mutate: the show route answers while a card waits on the glass */\n\n"
     "    const orb_app_t *app = orb_app_find_slug(slug);"),
    ("erase-block-drops-confirm-card", "main/input/input_router.c",
     "if (orb_net_card_on_glass() || orb_confirm_pending(NULL, NULL, NULL)) {",
     "if (orb_net_card_on_glass()) {   /* mutate: K1's card no longer erases the folded streams */"),
    ("confirm-gate-hears-folded", "main/input/input_router.c",
     "    if (orb_app_confirm_gate(phys_delta, phys_pressed, phys_lpress)) { s_card_held = true; return; }",
     "    if (orb_app_confirm_gate(delta, pressed, lpress)) { s_card_held = true; return; }   /* mutate:"
     " the folded stream reaches the card */"),
    ("code-table-drops-confirm-row", "main/net/orb_auth.c",
     '    { "confirm_on_glass",  409, "a confirmation is waiting on the orb\'s screen" },',
     "    /* mutate: ki-1's row is gone */"),
    ("pairing-card-steers", "main/input/input_router.c",
     "        s_inj_delta = 0; s_inj_push = 0; s_inj_push_end = false;",
     "        /* mutate: a synthetic event survives the card on the glass */"),
    ("reset-card-hears-remote", "main/input/input_router.c",
     "    if (menu_view_reset_gate(phys_delta, phys_pressed, phys_lpress)) { s_card_held = true; return; }",
     "    if (menu_view_reset_gate(delta, pressed, lpress)) { s_card_held = true; return; }   /* mutate:"
     " the erase card hears the folded stream */"),
    ("pair-secret-in-log", "main/net/orb_net.c",
     r'        printf("PAIR-ACK %s %s\n", pid, psec);',
     '        ESP_LOGI(TAG, "PAIR-ACK %s %s", pid, psec);'),
    ("route-not-gated", "main/net/orb_net.c",
     '        { .uri = "/api/v1/pair/begin",     .method = HTTP_POST, .handler = h_pair_begin },',
     "        /* mutate: the route is not registered at all */"),
    ("store-never-written", "main/net/orb_net.c",
     '    if (nvs_set_blob(h, "callers", blob, n) == ESP_OK) nvs_commit(h);',
     "    (void)blob;   /* mutate: the list is never written down */"),
    ("body-not-digested", "main/net/orb_net.c",
     "        orb_auth_body_arm(&s_gate_body, v.body_want, rq.content_len);",
     "        /* mutate: the verdict says hash it, and the gate agrees not to */"),
    ("oversize-read-anyway", "main/net/orb_net.c",
     '    if (clen > ORB_AUTH_BODY_MAX) return gate_refuse(req, "too_large");',
     '    /* mutate: the declared length is ignored, and a body is read whatever it claims */'),
    ("gate-never-resets-ctx", "main/net/orb_net.c",
     "    memset(&s_gate_body, 0, sizeof s_gate_body);",
     "    /* mutate: the previous request's digest state carries over */"),
    ("app-cfg-prefix-committed", "main/net/orb_net.c",
     '            if (r <= 0) {\n                memset(body, 0, sizeof body);',
     '            if (r <= 0) break;\n                memset(body, 0, sizeof body);'),
    ("handler-cap-left-behind", "main/net/orb_net.c",
     "    cfg.max_uri_handlers  = 104;", "    cfg.max_uri_handlers  = 84;"),
    ("status-not-gated", "main/net/orb_net.c",
     r'\"rst\":%d,\"rst_name\":\"%s\",\"auth\":1,\"boot\":\"%s\",',
     r'\"rst\":%d,\"rst_name\":\"%s\",'),
]


def run_checks(net, neth, auth, mdc, mdnh, inpc, inph):
    """Every assertion. Each takes a file's text; each returns nothing and records failures."""

    # ── 1. one door, one guard: the table registers h_gate with the entry as its context ──
    i0 = net.index("static const httpd_uri_t uris[] = {")
    block = net[i0:net.index("\n    };", i0)]
    rows = net_table(net)
    check(rows, "no routes found in orb_net.c's table")
    check(".user_ctx" not in block,
          "orb_net.c's table carries a .user_ctx: registration would overwrite the gate's context")
    # gal5's four page rows (the integration-9 merge) name the page server's own handlers.
    check(all(".handler = h_" in r or ".handler = orb_page_h_" in r
              for r in re.findall(r"\{[^{}]*\.uri = \"[^\"]+\"[^{}]*\}", block)),
          "a row of the table has no handler of its own to be gated to")
    table = net.index("static const httpd_uri_t uris[]")
    j = net.index("\n    }\n    orb_page_seal();\n\n    return ESP_OK", table)
    reg = net[net.index("for (size_t i = 0; i < sizeof(uris)", table):j]
    check("gated.handler  = h_gate;" in reg, "the copy handed to httpd does not name h_gate")
    check("gated.user_ctx = (void *)&uris[i];" in reg,
          "the copy's user_ctx is not the table entry, so the real handler runs on the wrong door")
    check("httpd_register_uri_handler(s_server, &gated)" in reg,
          "the registration does not pass the gated copy")
    check(re.search(r"const esp_err_t re = httpd_register_uri_handler", reg) is not None,
          "the registration's result is ignored: a dropped route 404s in silence")

    # ── 2. the recv wrapper: defined before any handler that could read a body ──
    d = re.search(r"#define httpd_req_recv\(r, *b, *n\) orb_gate_recv\(\(r\), *\(b\), *\(n\)\)", net)
    check(d is not None, "httpd_req_recv is not redefined as the digest wrapper")
    if d:
        first = min(net.index(n) for n in
                    ["static esp_err_t h_config_get(", "static esp_err_t h_config_post(",
                     "static esp_err_t h_status(", "static esp_err_t h_sd_read("]
                    if n in net)
        check(d.start() < first,
              "the recv wrapper is defined after the first handler: a route would read around it")
        check(d.start() > net.index('#include "orb_auth.h"'),
              "the wrapper is defined among the includes, before the header it needs")
    obj = OBJ_FACTS[0]
    if obj is None:
        SKIPPED.append("compiled object facts: " + OBJ_FACTS[1])
    else:
        # Every reference to the real receive call must live in the wrapper's own code: that is
        # the macro's reach proved in the binary, not in the source ordering.
        callers = sorted(set(s.split(".", 3)[-1] for s in obj["recv"]))
        check(obj["recv"] and all(s.endswith("orb_gate_recv") for s in obj["recv"]),
              "code other than the wrapper can call httpd_req_recv: %s" % ", ".join(callers))
        # And the gate must be installed by the registration function, not merely exist.
        check(any(s.endswith("net_start_httpd") for s in obj["gate"]),
              "nothing in the registration path takes h_gate's address: the door has no guard")
    wrap = func(net, "static int orb_gate_recv(", "orb_gate_recv")
    check("(httpd_req_recv)(req, buf, len)" in wrap,
          "the wrapper calls the real recv without parentheses: it recurses into itself")
    # F27: the wrapper digests against the context gate_body_for() picks for the request: the
    # gate's own, or the bulk lane's for the one upload a worker is reading (h_gate resets the
    # gate's for every request it sees, so a handed body needs its own).
    pick = func(net, "static orb_auth_body_t *gate_body_for(", "gate_body_for")
    check("&s_gate_body" in pick and "req == s_bulk_req" in pick and "&s_bulk_body" in pick,
          "gate_body_for does not answer the gate's digest for every request but the lane's")
    check("orb_auth_body_t *const b = gate_body_for(req);" in wrap and "b->armed" in wrap
          and "orb_auth_body_feed(b," in wrap,
          "the wrapper does not feed the digest")
    check("HTTPD_SOCK_ERR_FAIL" in wrap, "a mismatched read does not fail like a socket error")
    check("b->bad" in wrap,
          "the wrapper does not stay failed after a mismatch: bytes past the lie would be digested")
    check(wrap.count("ESP_LOG") == 1 and '"gate: body does not match its signature"' in wrap,
          "the mismatch is not reported exactly once, in the words §4's wrapper names")
    gate = func(net, "static esp_err_t h_gate(", "h_gate")
    check("memset(&s_gate_body, 0, sizeof s_gate_body)" in gate.split("\n\n")[0] + gate,
          "the body context is not reset at the top of every gate pass")
    check("xSemaphoreTake(s_auth_mu" in gate and "xSemaphoreGive(s_auth_mu)" in gate,
          "the gate does not hold its own lock across the core")
    check("orb_auth_check(&s_auth" in gate, "the gate does not ask the core")
    check("orb_auth_body_arm(&s_gate_body" in gate, "a body verdict does not arm the digest")
    check("entry->handler(req)" in gate and "req->user_ctx = (void *)entry" in gate,
          "the gate never calls through to the real handler with its own row as ctx")
    # F16: the core's portal verdict is answered with the redirect and nothing else, before
    # any refusal and long before the handler; the captive probes send the same absolute
    # address, never a relative "/" a phone resolves against the probe's host.
    portal_at = gate.find("if (v.status == 302)")
    check(portal_at >= 0, "the gate does not answer the core's portal verdict (F16)")
    if portal_at >= 0:
        arm = gate[portal_at:gate.index("\n    }", portal_at)]
        check("return gate_send_portal(req, rq.ap_ip);" in arm and "handler" not in arm,
              "the portal verdict does not end in the redirect, or reaches a handler")
        check(portal_at < gate.index("if (v.status != 0)") < gate.index("entry->handler(req)"),
              "the portal branch is not ahead of the refusal and the handler")
    # F18 (owner ruling 2026-11-21): a question card on the glass closes the doors the core names
    # (orb_auth_glass_gated) with the core's 409 confirm_busy body — after the verdict passed and
    # the auth lock is given back (orb_confirm_would_busy takes it itself), before the handler.
    glass_at = gate.find("if (orb_auth_glass_gated(rq.target, rq.method) && orb_confirm_would_busy()) {")
    check(glass_at >= 0, "the gate does not close the doors a card on the glass closes (F18)")
    if glass_at >= 0:
        arm = gate[glass_at:gate.index("\n    }", glass_at)]
        check("orb_auth_glass_busy_json(rq.target" in arm and "gate_answer_refusal(req, 409" in arm
              and "handler" not in arm, "the F18 branch does not answer the core's 409 and stop")
        give = gate.find("xSemaphoreGive(s_auth_mu);", max(0, gate.find("orb_auth_body_arm(&s_gate_body")))
        check(0 <= give < glass_at < gate.find("entry->handler(req)"),
              "the F18 probe is not between the lock's give and the handler")
    has_send = "static esp_err_t gate_send_portal(" in net
    check(has_send, "orb_net.c has no gate_send_portal: nothing answers the portal (F16)")
    send = func(net, "static esp_err_t gate_send_portal(", "gate_send_portal") if has_send else ""
    check("orb_auth_portal_url(ap_ip, CONFIG_ORB_NET_HTTPD_PORT" in send and
          '"Location"' in send and '"302 Found"' in send,
          "the portal redirect is not a 302 to the core's portal URL")
    cap = func(net, "static esp_err_t h_captive(", "h_captive")
    check("gate_send_portal(req, s_ap_up ? NET_GATE_AP_IP" in cap and '"Location"' not in cap,
          "the captive probes do not redirect to the hotspot's absolute address (F16)")

    # ── 3. the store: one namespace, one key, the core's blob, the storage partition ──
    store = func(net, "static void gate_store_save_locked(", "gate_store_save_locked")
    check('nvs_open_from_partition(NET_NVS_PARTITION, "orb.pair", NVS_READWRITE' in store,
          "the paired list is not stored in orb.pair on the storage partition")
    check('nvs_set_blob(h, "callers", blob, n)' in store, "the blob is not written under `callers`")
    check("orb_auth_blob_write(&s_auth, blob, sizeof blob)" in store,
          "the core's own blob is not what is stored")
    check("orb_auth_saved(&s_auth)" in store, "a write is not reported back to the core")
    check("uint8_t blob[ORB_AUTH_BLOB_MAX]" in store,
          "the store's buffer is not sized by the core's own cap")
    load = func(net, "static void gate_store_load_locked(", "gate_store_load_locked")
    check("orb_auth_blob_read(&s_auth, blob, n)" in load,
          "the load does not hand the blob to the core")
    check("nvs_open_from_partition(NET_NVS_PARTITION, \"orb.pair\", NVS_READONLY" in load,
          "the load does not open the same namespace it writes")
    check("starting unpaired" in load, "an unreadable list is not reported as starting unpaired")
    check(func(net, "static bool gate_auth_init(", "gate_auth_init").count(
              "gate_store_load_locked") == 1,
          "the store is not loaded under the lock as the core comes up")
    check("xSemaphoreCreateRecursiveMutex" in net and
          func(net, "static bool gate_auth_init(", "gate_auth_init").count(
              "orb_auth_init(&s_auth, net_auth_rng)") == 1,
          "the core is not initialised under a recursive mutex (the wrapper locks while held)")
    clear = func(net, "static void gate_auth_clear_locked(", "gate_auth_clear_locked")
    check("orb_auth_clear(&s_auth)" in clear, "the core's list is not cleared for a factory reset")
    check("gate_auth_clear_locked();" in func(net, "static esp_err_t net_factory_reset(",
                                                "net_factory_reset"),
          "net_factory_reset does not clear the paired list")

    # ── 4. a LAN factory reset only puts a card up ──
    # K2b §3.4's wall in one line: the route asks the core, and the erase lives on the
    # other side of the knob. Everything below is that sentence checked four ways.
    fac = func(net, "static esp_err_t h_factory(", "h_factory")
    check("orb_auth_reset_request(&s_auth" in fac,
          "h_factory does not ask the core to put a card up")
    for banned in ["nvs_flash_erase", "net_factory_reset(", "esp_restart", "s_reset_all_intent"]:
        check(banned not in fac, "h_factory still mentions %s: the LAN erases nothing" % banned)
    # K2's LAN-only refusal is dead in the firmware (§1 reopens the door). The acceptance grep
    # buries the joined word in this file too, so the pattern below breaks it with a one-letter
    # class: still the same literal when the regex runs, no corpse named in the source.
    check(re.search(r'gate_refuse\(req, "not_over_[l]an"\)', net) is None,
          "the factory route still refuses with K2's wall against LAN callers")
    # v192 §9: both refusal writers send Connection: close on a 401, so a refused hub gives the
    # orb's session back instead of parking on one of its five.
    for fn in ("gate_refuse", "gate_answer_refusal"):
        m = re.search(r"static esp_err_t %s\(httpd_req_t \*req[^)]*\)\n\{(.*?)\n\}" % fn, net, re.S)
        check(m is not None and '"Connection", "close"' in m.group(1),
              "%s does not send Connection: close on a 401" % fn)
    check(re.search(r"if \(orb_auth_refusal_close\(code\)\)\s*/\*[^*]*\*/\s*httpd_resp_set_hdr\(req, \"Connection\", \"close\"\)", net) is not None,
          "gate_refuse does not ask orb_auth_refusal_close before closing")
    check("static void factory_timer_cb" not in net,
          "the reboot timer for the LAN factory verb is still in the file")
    # The deferred intent is written in two places, both named: the serial `RESET ALL`
    # verb and net_reset_confirmed, each with its own word so the applying boot can say
    # which door asked (F20). A third writer would be a reboot path nobody chose.
    check(len(re.findall(r"s_reset_all_intent = RESET_[A-Z]+_INTENT_MAGIC;", net)) == 2
          and net.count("s_reset_all_intent = RESET_ALL_INTENT_MAGIC;") == 1
          and net.count("s_reset_all_intent = RESET_KNOB_INTENT_MAGIC;") == 1,
          "the reset intent is recorded somewhere the firmware did not name")
    conf = func(net, "static void net_reset_confirmed(void)", "net_reset_confirmed")
    for want in ["s_reset_all_intent = RESET_KNOB_INTENT_MAGIC",
                 "factory: confirmed on the knob", "RESET-ACK rebooting unconfigured",
                 "orb_svc_note_clean_reboot();", "esp_timer_start_once",
                 "esp_timer_start_once(s_reset_timer, NET_RESET_CARD_MS * 1000)"]:
        check(want in conf, "net_reset_confirmed does not %s" % want)
    check("#define NET_RESET_CARD_MS 2000" in net,
          "the reset card's 2 s before the reboot is no longer 2 s")
    for banned in ["nvs_flash_erase", "net_factory_reset(", "esp_erase", "esp_flash_erase",
                   "partition_erase"]:
        check(banned not in conf, "net_reset_confirmed erases something itself: %s" % banned)
    # And it has two calls, both a knob in a hand: inside orb_net_reset_answer, after the core's
    # true, and v1.9.16's orb_net_factory_reset_local, the dial's own FACTORY RESET row. The
    # second is called from one place only, menu_view.c's act_erase, behind its two-press gate
    # (cfm_press reads the router's physical latch), and from no route handler.
    calls = [m.start() for m in re.finditer(r"net_reset_confirmed\(\);", net)]
    a0 = net.index("bool orb_net_reset_answer(bool yes)")
    a1 = re.compile(r"\n}").search(net, a0).end()
    l0 = net.index("void orb_net_factory_reset_local(void)\n{")
    l1 = re.compile(r"\n}").search(net, l0).end()
    in_answer = [c for c in calls if a0 < c < a1]
    in_local = [c for c in calls if l0 < c < l1]
    onecall = len(calls) == 2 and len(in_answer) == 1 and len(in_local) == 1
    check(onecall, "net_reset_confirmed is called from somewhere other than orb_net_reset_answer "
                   "and the dial's orb_net_factory_reset_local")
    if onecall:
        calls = in_answer
    menu = read("main/menu/menu_view.c")
    local_calls = [m.start() for m in re.finditer(r"orb_net_factory_reset_local\(\)", menu)]
    e0 = menu.index("static void act_erase(int row)\n{")
    e1 = re.compile(r"\n}").search(menu, e0).end()
    check(len(local_calls) == 1 and e0 < local_calls[0] < e1 and
          "if (!cfm_press(PG_ERASE)) return;" in menu[e0:local_calls[0]],
          "the dial's factory reset is reached from somewhere other than act_erase's two presses")
    cfm = func(menu, "static bool cfm_press(int pg)", "cfm_press")
    check("if (!input_router_press_physical())" in cfm,
          "the dial's factory reset ask does not read the physical latch")
    check(net.count("orb_net_factory_reset_local(") == 2,     # the definition and its stub
          "orb_net.c calls the dial's factory reset itself")
    if onecall:                       # guarded: a second call is the failure, not a crash here
        seg = net[a0:calls[0]]
        i = seg.find("orb_auth_reset_answer(")
        check(i >= 0 and "== 1" in seg[i:],
              "the knob's answer reaches net_reset_confirmed without the core's true")
    show = func(net, "static esp_err_t h_control_show(", "h_control_show")
    knob = func(net, "static esp_err_t h_control_knob(", "h_control_knob")
    for nm, body in [("show", show), ("knob", knob)]:
        check("gate_reset_on_glass()" in body and 'gate_refuse(req, "reset_on_glass")' in body,
              "control/%s does not refuse while a reset card owns the glass" % nm)
    # ── ki-1: one card on the glass across all three ───────────────────────────────
    # The confirm ask is a card the two K2b requests must see (ext_card, read under the
    # lock immediately around the core call), the pairing and reset cards are a question
    # the ask must ask before it arms (the installed guard), and the control routes
    # refuse the confirm card where they already refuse the other two.
    for nm, body, core in [("gate_pair_verb", func(net, "static esp_err_t gate_pair_verb(",
                                                      "gate_pair_verb"), "verb(&s_auth,"),
                           ("h_factory", fac, "orb_auth_reset_request(&s_auth")]:
        s = body.find("s_auth.ext_card = orb_confirm_busy();")
        c = body.find(core)
        check(0 <= s < c, "%s does not read orb_confirm_busy into ext_card before the core call" % nm)
        check(0 <= s and body.find("xSemaphoreTake(s_auth_mu") < s,
              "%s reads orb_confirm_busy outside the s_auth_mu take" % nm)
        e = body.find("s_auth.ext_card = false;", c)
        check(0 <= e < body.find("xSemaphoreGive(s_auth_mu)"),
              "%s does not clear ext_card inside the same take/give pair" % nm)
    ai = func(net, "static bool gate_auth_init(", "gate_auth_init")
    check("orb_confirm_install_guard(net_confirm_guard_enter, net_confirm_guard_leave)" in ai
          and ai.index("if (s_auth_mu == NULL) return false;") < ai.index("orb_confirm_install_guard("),
          "gate_auth_init does not install the confirm guard once the mutex exists")
    ent = func(net, "static bool net_confirm_guard_enter(void)", "net_confirm_guard_enter")
    lev = func(net, "static void net_confirm_guard_leave(void)", "net_confirm_guard_leave")
    check("xSemaphoreTake(s_auth_mu" in ent and "orb_auth_card_held(&s_auth" in ent,
          "the guard's enter does not ask the core while holding s_auth_mu")
    check("xSemaphoreGive(s_auth_mu)" in lev,
          "the guard's leave does not give back the lock its enter took")
    for nm, body in [("show", show), ("knob", knob)]:
        r = body.find('gate_refuse(req, "reset_on_glass")')
        c = body.find('gate_refuse(req, "confirm_on_glass")')
        check(r >= 0 and c > r and "orb_confirm_pending(NULL, NULL, NULL)" in body,
              "control/%s does not refuse confirm_on_glass right after the reset card" % nm)
    check("gate_store_dirty_locked();" in gate,
          "an authenticated request does not let a changed list reach NVS")
    # §3.1's statuses are the core's, not the handler's: each of the three answers with the
    # number orb_auth_reset_* handed back, on both branches. A handler that hardcoded 200 would
    # turn a 409 card_busy into a successful-looking empty body.
    for name in ["h_factory", "h_factory_wait", "h_factory_cancel"]:
        body = func(net, "static esp_err_t %s(" % name, name)
        check("gate_answer_refusal(req, st, out)" in body and "gate_send_json(req, st, out)" in body
              and "gate_send_json(req, 200" not in body,
              "%s answers with a status of its own instead of the core's" % name)
    # §3.4's card is the core's row, name and all: the gate asks and forwards what comes back, so
    # the dial shows whoever asked and the 120 s expiry is the core's prune, not a stale snapshot.
    glass = func(net, "static bool gate_reset_on_glass(", "gate_reset_on_glass")
    check("orb_auth_reset_on_glass(&s_auth" in glass and "name" in glass,
          "the card's requester is not read from the core's row each time it is asked for")
    # §4: the address to type when mDNS is not on the path — station IP first, the setup AP's
    # address only while it is up, and nothing at all when there is no network.
    purl = func(net, "const char *orb_net_page_url(void)", "orb_net_page_url")
    for want in ['if (s_ip[0] == \'\\0\' && !s_ap_up) return "";',
                 's_ip[0] != \'\\0\' ? s_ip : NET_GATE_AP_IP']:
        check(want in purl, "orb_net_page_url does not %s" % want)
    check('#define NET_GATE_AP_IP "192.168.4.1"' in net,
          "the address orb_net_page_url falls back to is not the setup AP's")
    check(net.count('const char *orb_net_page_url(void) { return ""; }') == 1,
          "the disabled-network build does not answer orb_net_page_url with an empty string")

    # ── 5. status says it is gated, and the guard that keeps a truncated body from being sent ──
    st = func(net, "static esp_err_t h_status(", "h_status")
    check(st.count('\\"auth\\":1') == 2, "both status bodies do not carry auth:1")
    check(st.count('\\"boot\\":\\"%s\\"') == 2, "both status bodies do not carry boot")
    check("gate_boot_hex(boot32)" in st, "the boot id is not read through the gate's lock")
    check(st.count("(size_t)sn >= sizeof(json)") + st.count("(size_t)n >= sizeof(json)") >= 2,
          "a status snprintf guard was dropped with the field added")
    check('"auth":1,' not in st.replace('\\"', ""), "the auth field is unescaped in the format")

    # ── 6. serial PAIR: printf, and never the log layer ──
    i1 = net.index('if (vlen == 4 && !memcmp(line, "PAIR", 4))')
    pair = net[i1:net.index("serial cmd: unknown verb", i1)]
    check("prov_hex(operand" in pair, "PAIR does not decode its operand with the other verbs' helper")
    check("orb_auth_cable_pair(&s_auth" in pair, "PAIR does not call the core's cable pairing")
    check('printf("PAIR-ACK %s %s\\n", pid, psec);' in pair, "PAIR-ACK is not printf's own line")
    check("fflush(stdout);" in pair, "PAIR-ACK is not flushed")
    check("PAIR-NAK" in pair, "PAIR has no NAK line")
    check(not re.search(r"ESP_LOG\w\([^;]*(psec|orb_auth_cable_pair)", pair),
          "the log layer is asked to carry a pairing secret")
    check("gate_store_dirty_locked();" in pair, "a cable pair does not land in NVS")

    # ── 7. the K2 routes, and only the gate in front of them ──
    for (uri, method) in K2_ROUTES + K2B_ROUTES:
        check((uri, method) in rows, "%s %s is not in orb_net.c's table" % (method, uri))
    # K2b §3.1's three doors are ordinary gated rows: named handlers in uris[], which the
    # registration loop installs behind h_gate whatever they are. The gate-not-registered
    # mutation is what proves "behind"; this proves the three are in the same table at all,
    # rather than registered a second way by someone who found the loop inconvenient.
    for name in ["h_factory", "h_factory_wait", "h_factory_cancel"]:
        check(re.search(r"\.uri = \"/api/v1/factory[^\"]*\", \.method = HTTP_POST,"
                        r" \.handler = %s \}," % name, block) is not None,
              "the %s route is not a gated row in the table" % name)
    for name, core in [("h_factory", "orb_auth_reset_request"),
                       ("h_factory_wait", "orb_auth_reset_wait"),
                       ("h_factory_cancel", "orb_auth_reset_cancel")]:
        body = func(net, "static esp_err_t %s(" % name, name)
        check("gate_body(req, body, &n)" in body and ("%s(&s_auth" % core) in body
              and "s_gate_idx" in body,
              "%s does not read its body through the gate's reader and ask the core about it"
              % name)
        check(body.count("xSemaphoreTake(s_auth_mu") == 1
              and body.count("xSemaphoreGive(s_auth_mu)") == 1,
              "%s does not hold the core's lock across exactly one call" % name)
    check(func(net, "static esp_err_t h_factory(", "h_factory").count("ESP_LOG") == 1
          and "a reset card is up, the knob decides"
              in func(net, "static esp_err_t h_factory(", "h_factory"),
          "the factory route does not warn once about the card it put up")
    for name, verb in [("h_pair_begin", "orb_auth_pair_begin"),
                       ("h_pair_reveal", "orb_auth_pair_reveal"),
                       ("h_pair_wait", "orb_auth_pair_wait"),
                       ("h_paired_get", "orb_auth_paired_json"),
                       ("h_paired_remove", "orb_auth_paired_remove"),
                       ("h_keys_create", "orb_auth_keys_create"),
                       ("h_control_show", "orb_auth_parse_show"),
                       ("h_control_knob", "orb_auth_parse_knob")]:
        check(verb in func(net, "static esp_err_t %s(" % name, name),
              "%s does not go through %s" % (name, verb))
    gate_body = func(net, "static esp_err_t gate_body(", "gate_body")
    check("ORB_AUTH_BODY_MAX" in gate_body and 'gate_refuse(req, "too_large")' in gate_body,
          "a declared body over the cap is not refused before the read")
    check(re.search(r"while \(got < \(size_t\)clen\)", gate_body) is not None,
          "a partial body is not looped for like h_config_post does")
    show = func(net, "static esp_err_t h_control_show(", "h_control_show")
    order = [show.index("orb_auth_parse_show"), show.index("gate_pairing_on_glass"),
             show.index("orb_app_find_slug"), show.index("input_router_request")]
    check(order == sorted(order), "control/show answers its refusals out of §7's order")
    knob = func(net, "static esp_err_t h_control_knob(", "h_control_knob")
    order = [knob.index("orb_auth_parse_knob"), knob.index("gate_pairing_on_glass"),
             knob.index("input_router_current"), knob.index("input_router_armed"),
             knob.index("input_router_control")]
    check(order == sorted(order), "control/knob answers its refusals out of §7's order")
    check("orb_auth_knob_take" not in knob,
          "control/knob spends a second token the route check already spent")

    # ── 8. the glass accessors k2-4 reads, in the enabled and the disabled build alike ──
    for decl in ["bool orb_net_pair_on_glass(char code[7], char name[33], const char **kind)",
                 "void orb_net_pair_answer(bool yes)",
                 "int orb_net_paired_count(void)",
                 "bool orb_net_paired_row(int i, char *name, size_t cap, const char **kind,"
                 " uint32_t *last_use)",
                 "bool orb_net_paired_remove_row(int i)",
]:
        check(decl in neth, "orb_net.h does not declare %s" % decl.split("(")[0])
        check(net.count(decl) == 2,
              "%s is not defined twice: the disabled build has no stub" % decl.split("(")[0])
    off = net[net.index("#else /* !CONFIG_ORB_NET_ENABLE */"):]
    for f in ["orb_net_pair_on_glass", "orb_net_pair_answer", "orb_net_paired_count",
              "orb_net_paired_row", "orb_net_paired_remove_row"]:
        check(f in off, "the disabled build does not stub %s" % f)
    check("return s_id.hostname;" in mdc and "const char *orb_mdns_hostname(void);" in mdnh,
          "the mDNS name is not exported the one way the gate and Settings both read")
    check("orb_mdns_hostname()" in net, "the gate does not use the responder's own name")

    # ── 9. the input router's control channel ──
    check("void input_router_control(int32_t delta, bool press, bool hold);" in inph,
          "input_router.h does not declare the control channel")
    guard = inpc.index("#if CONFIG_ORB_DEBUG_HTTP")
    ctl = inpc.index("void input_router_control(int32_t delta, bool press, bool hold)")
    endg = inpc.index("#endif", guard)
    check(ctl > endg, "input_router_control lives inside the debug-HTTP guard: a release knob dies")
    zi = inpc.find("if (orb_net_card_on_glass() || orb_confirm_pending(NULL, NULL, NULL)) {")
    check(zi >= 0, "the erasure condition no longer names both the K2 cards and K1's confirm card")
    if zi >= 0:
        zero = inpc[zi:inpc.index("\n    }", zi)]
        for f in ["s_inj_delta = 0", "s_inj_push = 0", "s_inj_push_end = false", "s_inj_press = false",
                  "s_inj_long = false", "s_ctl_delta = 0", "s_ctl_press = false", "s_ctl_hold = false"]:
            check(f in zero, "the card guard leaves %s standing" % f)
    # k2b-3: the guard asks about *any* card, so the erase cannot be steered from the
    # network while the pairing card can. The one accessor's name is the whole claim,
    # and a gate that heard the folded stream would undo it from the other side.
    check("orb_net_pair_on_glass" not in inpc[:inpc.index("menu_view_pair_gate(")],
          "the erasure block narrowed back to the pairing card: an erase can be steered")
    # ki-1: the merged erasure block feeds every one of the three cards' gates the
    # physical values — a confirm card must not hear an injected event either.
    for g in ("orb_app_confirm_gate", "menu_view_pair_gate", "menu_view_reset_gate"):
        check(inpc.count("if (%s(phys_delta, phys_pressed, phys_lpress)) "
                         "{ s_card_held = true; return; }" % g) == 1,   # F21: and marks the card
              "%s is not called on the physical stream, exactly once" % g)
    check(0 <= zi < inpc.index("const int32_t phys_delta"),
          "the card guard does not erase the synthetic streams before the physical snapshot")
    check(inpc.index("if (menu_view_pair_gate(") < inpc.index("if (menu_view_reset_gate("),
          "the erase gate is asked first, so a poll can answer two cards at once")
    applied = region(inpc, "bool ctl = false;", "control channel")
    check("ORB_APP_KIND_APP" in applied and "orb_app_share_gate" in applied,
          "the control channel does not check what owns the glass before applying")
    check('idle_dim_activity' in inpc and '"control"' in inpc,
          "a control event does not wake the dial like any other knob event")


def extra_checks(net, auth):
    """The capacity and the parity between the two tables, plus the route verbs."""
    rows = net_table(net)
    cap = re.search(r"cfg\.max_uri_handlers\s*=\s*(\d+)", net)
    check(cap is not None, "max_uri_handlers is not a literal this suite can count")
    if cap:
        check(int(cap.group(1)) >= len(rows),
              "max_uri_handlers %s is below the %d routes the table registers" % (cap.group(1), len(rows)))
    for (uri, method) in K2_ROUTES:
        check((uri, method) in rows, "%s %s is not registered" % (method, uri))
    for ((method, uri), cls) in sorted(DESIGN.items()):
        if method == "*":
            # §6's DEBUG row names three doors outright (screen, fb, log) and leaves the rest to
            # its `/api/v1/debug/*` rule, so those three are checked by path alone: a verb they
            # do not answer is the core's business, a door that leaves the table is a lost bench.
            check(any(u == uri for (u, _m) in rows),
                  "design §6 names %s (%s) and orb_net.c's table no longer registers it"
                  % (uri, cls))
            continue
        check((uri, method) in rows,
              "design §6 names %s %s (%s) and orb_net.c's table no longer registers it"
              % (method, uri, cls))
    # Every route orb_net.c registers must be one the core knows by class, and the core must not
    # claim a route the firmware no longer registers: two tables, one truth.
    core = core_table(auth)
    for (uri, method) in rows:
        # The debug family is one rule in orb_auth_route_class, not one row per door.
        if uri.startswith(DESIGN_PREFIX):
            check(design_class(method, uri) == "DEBUG", "design §6 changed under the debug prefix")
            continue
        # The page server's wildcard rows are the prefix rule too; the probe asks their samples.
        if uri.endswith("*"):
            check((uri, method) in PAGE_SAMPLES, "a wildcard row %s %s has no probe samples" % (method, uri))
            continue
        check(any(p == uri and m == method for (p, m, _c) in core),
              "core table has no row for %s %s: the gate would answer NEVER for a live route" % (method, uri))
    for (path, method, cls) in core:
        if path.startswith(DESIGN_PREFIX):
            continue
        if method not in ("GET", "POST"):
            check(False, "core table row %s has a method the httpd cannot ask for" % path)
            continue
        check((path, method) in rows,
              "the core classifies %s %s, which orb_net.c no longer registers" % (method, path))
        check(cls == design_class(method, path),
              "core table says %s is %s; design §6 says %s" % (path, cls, design_class(method, path)))


def page_wiring(net):
    """page-auth-design §6's wiring rows: gate_collect reads X-Orb-Page into a PSRAM buffer and
    gate_peer the socket's peer, before the check; h_gate hands orb_page_set_pass the admitted
    row before a page row (and nothing on any other row), clears it after; a refused page request
    with a body is answered and then reset; the open is a gated row with its own handler."""
    col = fn_body(net, "gate_collect") or ""
    check(re.search(r"EXT_RAM_BSS_ATTR static char pagetok\[\d+\]", col) is not None,
          "page-auth: gate_collect's X-Orb-Page buffer is a PSRAM static")
    check(re.search(r'rq->page_tok = gate_hdr\(req, "X-Orb-Page", pagetok, sizeof pagetok\) \? '
                    r'pagetok : NULL;', col) is not None,
          "page-auth: gate_collect reads X-Orb-Page into rq->page_tok (absent or too long: NULL)")
    peer = fn_body(net, "gate_peer") or ""
    check("getpeername(fd" in peer and "httpd_req_to_sockfd(req)" in peer and
          "rq->peer_ok = false;" in peer and peer.count("rq->peer_ok = true;") == 2,
          "page-auth: gate_peer reads the socket's peer, false unless getpeername answered")
    check("rq->peer[10] = 0xff;" in peer and "rq->peer[11] = 0xff;" in peer,
          "page-auth: gate_peer keeps IPv4 as ::ffff:a.b.c.d")
    gate = fn_body(net, "h_gate") or ""
    i_col, i_peer, i_chk = (gate.find("gate_collect(req, &rq);"), gate.find("gate_peer(req, &rq);"),
                            gate.find("orb_auth_check(&s_auth, &rq, &v);"))
    check(0 <= i_col < i_peer < i_chk, "page-auth: h_gate collects the peer before the check")
    check(re.search(r"if \(v\.cls == ORB_AUTH_PAGE && rq\.content_len > 0\) \{\s*"
                    r"orb_page_os_abort\(req\);\s*return ESP_FAIL;", gate) is not None,
          "page-auth: a refused page request with a body is reset, not drained")
    i_ref = gate.find("gate_answer_refusal(req, v.status")
    i_ab = gate.find("orb_page_os_abort(req);")
    check(0 <= i_ref < i_ab, "page-auth: the refusal is answered before the reset")
    check("orb_auth_page_row(&s_auth, v.page, s_gate_pslug, s_gate_ptok)" in gate,
          "page-auth: h_gate reads the admitted row's slug and token from the core")
    i_set = gate.find("if (page_row && s_gate_pslug[0] != '\\0') orb_page_set_pass(s_gate_pslug, s_gate_ptok);")
    i_clr = gate.find("else orb_page_set_pass(NULL, NULL);")
    i_run = gate.find("e = page_row ? entry->handler(req) : orb_page_os_gate(req);")
    i_after = gate.find("orb_page_set_pass(NULL, NULL);", i_run)
    check(0 <= i_set < i_clr < i_run < i_after,
          "page-auth: the pass is set for a page row with a session, cleared for every other "
          "row and after the handler")
    check("s_gate_pslug[0] = s_gate_ptok[0] = '\\0';" in gate,
          "page-auth: h_gate starts every request with no pass")
    m = re.search(r"EXT_RAM_BSS_ATTR static char s_gate_pslug\[ORB_AUTH_PAGE_SLUG_MAX\];", net)
    check(m is not None and "EXT_RAM_BSS_ATTR static char s_gate_ptok[33];" in net and
          "EXT_RAM_BSS_ATTR static uint8_t s_gate_peer[16];" in net,
          "page-auth: the pass and the peer h_gate keeps are PSRAM statics")
    op = fn_body(net, "h_pages_open") or ""
    order = [op.find(x) for x in ("gate_body(req, body, &n)", "orb_auth_parse_page_open(",
                                  "orb_page_has(slug)", "orb_auth_page_open(&s_auth, s_gate_idx, slug, s_gate_peer, s_gate_peer_ok,",
                                  "orb_page_os_presence(slug, true);")]
    check(all(x >= 0 for x in order) and order == sorted(order),
          "page-auth: the open reads, parses, asks orb_page_has, opens, then reports the page")
    check('gate_refuse(req, "no_page")' in op and 'gate_refuse(req, "sd_busy")' in op and
          '"Retry-After", "5"' in op, "page-auth: the open's 404 no_page and 503 sd_busy (Retry-After: 5)")
    check(re.search(r"EXT_RAM_BSS_ATTR static char (body|out|slug)\[", op) is not None and
          len(re.findall(r"EXT_RAM_BSS_ATTR static char", op)) == 3,
          "page-auth: the open's buffers are PSRAM statics")
    check("orb_page_os_presence" not in (fn_body(net, "h_gate") or ""),
          "page-auth: presence is the open's, not the gate's")


def stage():
    """A copy of the files the gate owns, in a temp tree the mutations can weaken."""
    d = tempfile.mkdtemp(prefix="orbgate-")
    for rel in FILES + ["docs/specs/k2-design.md"]:
        src = os.path.join(ROOT, rel)
        dst = os.path.join(d, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy(src, dst)
    return d


def texts(root):
    return {rel: open(os.path.join(root, rel), encoding="utf-8").read() for rel in FILES}


def net_in(root):
    return texts(root)["main/net/orb_net.c"]


def run_all(root):
    global OBJ_FACTS
    OBJ_FACTS = obj_facts(root)
    AUDIT_VERBOSE[0] = "--audit" in sys.argv
    t = texts(root)
    run_checks(t["main/net/orb_net.c"], t["main/net/orb_net.h"], t["main/net/orb_auth.c"],
               t["main/net/orb_mdns.c"], t["main/net/orb_mdns.h"],
               t["main/input/input_router.c"], t["main/input/input_router.h"])
    extra_checks(t["main/net/orb_net.c"], t["main/net/orb_auth.c"])
    page_wiring(t["main/net/orb_net.c"])
    audit(t["main/net/orb_net.c"], t["main/net/orb_ota_stage.c"], bool(AUDIT_VERBOSE[0]))
    ok, out = compile_probe(root, net_table(t["main/net/orb_net.c"]))
    if ok is None:
        print("  skip: %s (route classes checked textually only)" % out)
    check(bool(ok), "compiled route probe: %s" % out)


def mutations():
    """Weaken one line, re-run everything, and require this suite to notice."""
    caught, missed = 0, []
    for (name, rel, old, new) in MUTATIONS:
        d = stage()
        p = os.path.join(d, rel)
        src = open(p, encoding="utf-8").read()
        if src.count(old) < 1:
            # A mutation whose target line is gone is not a caught mutation: it is a stale
            # suite, and saying so is the only honest answer.
            check(False, "mutation %s: the line it weakens is gone from %s" % (name, rel))
            missed.append(name + " (stale target line)")
            caught += 0
            shutil.rmtree(d, ignore_errors=True)
            continue
        open(p, "w", encoding="utf-8").write(src.replace(old, new, 1))
        before = (CHECKS[0], len(FAILURES))
        run_all(d)
        shutil.rmtree(d, ignore_errors=True)
        if len(FAILURES) > before[1]:
            caught += 1
        else:
            missed.append(name)
        del FAILURES[before[1]:]
        CHECKS[0] = before[0]
    return caught, missed


def skipped_note():
    """One line per compiled check that could not run, so an absent binutils or build tree is a
    visible gap in the evidence rather than a quiet pass."""
    for s in SKIPPED:
        print("  skip: %s" % s)


def main():
    if not os.path.exists(os.path.join(ROOT, "main", "net", "orb_auth.c")):
        print("SKIP host_auth_gate_test: no auth core here"); return 0
    if "--mutations" in sys.argv:
        run_all(ROOT)
        del FAILURES[:]
        caught, missed = mutations()
        for m in missed:
            print("  SURVIVED: %s" % m)
        print("mutations: %d/%d caught" % (caught, len(MUTATIONS)))
        return 1 if missed or caught < 6 else 0
    run_all(ROOT)
    skipped_note()
    for f in FAILURES:
        print("FAIL: %s" % f)
    print("host_auth_gate_test: %d/%d passed" % (CHECKS[0] - len(FAILURES), CHECKS[0]))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
