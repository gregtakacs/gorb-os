#!/usr/bin/env python3
"""host_face_time_test.py — SH (orb-os-net docs/specs/sh-design.md §10): the daily check-in's
`holds.themes`, and the face time each theme earns on the glass, on host gcc.

Two pure files are compiled VERBATIM here:
  - main/net/orb_face_time_core.c — the T5 meter: whether a theme is on the glass right now
    (its own app showing, nothing over it, the display lit — dimmed counts, a level of 0 is
    off), and the day's table of whole seconds per theme (at most 64 rows, newest-first by
    last shown, reset when the UTC day moves on, never down within a boot, capped at 86400,
    nothing counted while the clock is not synced);
  - main/net/orb_studio_core.c — the check-in body that carries it: `holds.themes`, the held
    pairs verbatim and newest-first, cut to the 4096-byte body, `faceS` only when measured,
    no `holds` at all when the card cannot be listed.

The site's grammar is matched exactly (orb-os-net src/lib/orb-delivery.ts parseCheckinBody /
asCheckinThemes): the check-in takes firmware, apps, freeKb, telemetry, holds and lan and
nothing else, so a body carrying `holds` carries no top-level `themes`; an item is
{id, serial, faceS?}; at most 64; no id twice; faceS 0..86400.

The lints pin the glue a host build cannot run: the check-in hands the meter's numbers to the
builder, the router's poll feeds the meter, and both new files are in the firmware build.

Run:  python3 tools/host_face_time_test.py              (rc 0 = pass)
      python3 tools/host_face_time_test.py --mutations  (also prove the checks bite)
"""
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
NET = os.path.join(ROOT, "main", "net")
CORE = os.path.join(NET, "orb_studio_core.c")
FACE = os.path.join(NET, "orb_face_time_core.c")
JSON_C = os.path.join(ROOT, "main", "app", "orb_json.c")
CLAIM_C = os.path.join(NET, "orb_claim_core.c")

RAN = [0]
QUIET = False

HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "orb_studio_core.h"
#include "orb_face_time_core.h"

static int unhexb(const char *h, char *out, size_t cap)
{
    size_t n = strlen(h);
    if (n == 1 && h[0] == '-') { out[0] = 0; return 0; }
    if (n % 2 || n / 2 + 1 > cap) return -1;
    for (size_t i = 0; i < n / 2; i++) { unsigned v; if (sscanf(h + 2 * i, "%2x", &v) != 1) return -1; out[i] = (char)v; }
    out[n / 2] = 0;
    return (int)(n / 2);
}

static char kv_buf[32768];
static const char *kv(const char *k)
{
    size_t kl = strlen(k);
    for (char *p = kv_buf; p && *p; ) {
        char *nl = strchr(p, '\n');
        if (!strncmp(p, k, kl) && p[kl] == '=') {
            static char v[8][8192]; static int vi;
            char *o = v[vi++ & 7];
            size_t n = nl ? (size_t)(nl - p - kl - 1) : strlen(p + kl + 1);
            memcpy(o, p + kl + 1, n); o[n] = 0;
            return o;
        }
        p = nl ? nl + 1 : NULL;
    }
    return NULL;
}
static long kvn(const char *k, long d) { const char *v = kv(k); return v ? strtol(v, NULL, 10) : d; }

static orb_studio_app_t   apps[64];
static char               app_s[64][128], app_v[64][128];
static orb_studio_theme_t themes[160];
static char               theme_s[160][128];
static int32_t            faces[160];

/* "slug=ver;slug=ver" */
static int parse_apps(const char *s)
{
    int n = 0;
    while (s && *s && n < 64) {
        const char *e = strchr(s, ';'); size_t len = e ? (size_t)(e - s) : strlen(s);
        char item[128]; if (len >= sizeof item) len = sizeof item - 1;
        memcpy(item, s, len); item[len] = 0;
        char *eq = strchr(item, '=');
        if (eq) { *eq = 0; snprintf(app_s[n], 128, "%s", item); snprintf(app_v[n], 128, "%s", eq + 1);
                  apps[n].slug = app_s[n]; apps[n].version = app_v[n]; apps[n].held = false; n++; }
        s = e ? e + 1 : NULL;
    }
    return n;
}

/* themes "id=serial@baked;..." ("-" = the card would not list); faces "s,s,..." per theme,
 * -1 = not measured; no `faces` key = no face arm at all (the old body). */
static int parse_holds(orb_studio_holds_t *h)
{
    memset(h, 0, sizeof *h);
    static char fw[256];   /* kv's answers rotate through 8 buffers: keep the one the body reads */
    snprintf(fw, sizeof fw, "%s", kv("fw") ? kv("fw") : "");
    h->firmware = fw;
    h->apps = apps; h->n_apps = parse_apps(kv("apps"));
    h->themes = themes;
    const char *s = kv("themes"); int n = 0;
    if (s && !strcmp(s, "-")) s = NULL, n = -1;
    while (s && *s && n < 160) {
        const char *e = strchr(s, ';'); size_t len = e ? (size_t)(e - s) : strlen(s);
        char item[128]; if (len >= sizeof item) len = sizeof item - 1;
        memcpy(item, s, len); item[len] = 0;
        char *at = strchr(item, '@'); if (at) *at = 0;
        char *eq = strchr(item, '=');
        if (eq) { *eq = 0; snprintf(theme_s[n], 128, "%s", item); themes[n].id = theme_s[n];
                  themes[n].serial = (uint32_t)strtoul(eq + 1, NULL, 10);
                  themes[n].baked_s = at ? (uint32_t)strtoul(at + 1, NULL, 10) : 0; n++; }
        s = e ? e + 1 : NULL;
    }
    h->n_themes = n;
    const char *f = kv("faces");
    if (f) {
        for (int i = 0; i < 160; i++) faces[i] = -1;
        for (int i = 0; *f && i < 160; i++) {
            char *end; faces[i] = (int32_t)strtol(f, &end, 10);
            f = *end == ',' ? end + 1 : end;
        }
        h->face_s = faces;
    }
    h->free_kb = (uint32_t)kvn("free", 0);
    h->lan_ip = kv("lan");
    return 1;
}

static orb_face_t ft;

int main(void)
{
    static char line[70000], out[8192];
    orb_face_init(&ft);
    while (fgets(line, sizeof line, stdin)) {
        line[strcspn(line, "\n")] = 0;
        const char op = line[0];
        const char *a = line[1] ? line + 2 : "";
        if (op == 'C' || op == 'B' || op == 'E') {         /* <hex of k=v lines> */
            if (unhexb(a, kv_buf, sizeof kv_buf) < 0) { puts("BAD"); fflush(stdout); continue; }
            const size_t cap = (size_t)kvn("cap", 4096);
            orb_studio_holds_t h; parse_holds(&h);
            int r;
            if (op == 'C') {
                orb_studio_telemetry_t t = { kvn("tel", 0), (uint32_t)kvn("up", 0), (uint32_t)kvn("resets", 0),
                                             kv("last"), (uint32_t)kvn("heap", 0) };
                r = orb_studio_core_checkin_body(out, cap, &h, &t);
            } else if (op == 'B') {
                r = orb_studio_core_session_body(out, cap, &h, false);
            } else {
                orb_studio_report_t rp; memset(&rp, 0, sizeof rp);
                rp.holds = &h;
                r = orb_studio_core_report_body(out, cap, &rp);
            }
            if (r < 0) printf("BODY -1\n"); else printf("BODY %d %s\n", r, out);
        }
        else if (op == 'I') { orb_face_init(&ft); puts("OK"); }
        else if (op == 'T') {                              /* now_ms synced utc id|- */
            unsigned long now; int syn; long long utc; char id[128];
            if (sscanf(a, "%lu %d %lld %127s", &now, &syn, &utc, id) != 4) { puts("BAD"); fflush(stdout); continue; }
            orb_face_tick(&ft, (uint32_t)now, syn != 0, (int64_t)utc, strcmp(id, "-") ? id : NULL);
            puts("OK");
        }
        else if (op == 'S') {                              /* synced utc id */
            int syn; long long utc; char id[128];
            if (sscanf(a, "%d %lld %127s", &syn, &utc, id) != 3) { puts("BAD"); fflush(stdout); continue; }
            printf("SECS %ld\n", (long)orb_face_secs(&ft, id, syn != 0, (int64_t)utc));
        }
        else if (op == 'N') {                              /* the table, newest-first */
            printf("TABLE %d", ft.n);
            for (int i = 0; i < ft.n; i++) printf(" %s", ft.e[i].id);
            printf("\n");
        }
        else if (op == 'V') {   /* app is_app covered live stem dimmed lit dim  ("-" = NULL) */
            char app[64], live[64], stem[128]; int isapp, cov, dimmed, lit, dim;
            if (sscanf(a, "%63s %d %d %63s %127s %d %d %d", app, &isapp, &cov, live, stem, &dimmed, &lit, &dim) != 8) {
                puts("BAD"); fflush(stdout); continue; }
            const orb_face_view_t v = { strcmp(app, "-") ? app : NULL, isapp != 0, cov != 0,
                                        strcmp(live, "-") ? live : NULL, strcmp(stem, "-") ? stem : NULL,
                                        dimmed != 0, (uint8_t)lit, (uint8_t)dim };
            const char *s = orb_face_showing(&v);
            printf("SHOW %s\n", s ? s : "-");
        }
        else puts("BAD");
        fflush(stdout);
    }
    return 0;
}
"""


def build(core_src=None, face_src=None, strict=True):
    d = tempfile.mkdtemp(prefix="facetime-")
    core = os.path.join(d, "orb_studio_core.c")
    face = os.path.join(d, "orb_face_time_core.c")
    with open(core, "w") as f:
        f.write(core_src if core_src is not None else open(CORE).read())
    with open(face, "w") as f:
        f.write(face_src if face_src is not None else open(FACE).read())
    h = os.path.join(d, "harness.c")
    with open(h, "w") as f:
        f.write(HARNESS)
    exe = os.path.join(d, "facetime")
    cmd = ["gcc", "-std=c11", "-O1", "-g", "-Wall", "-Wextra"] + (["-Werror"] if strict else []) + [
        "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-I", NET,
        "-I", os.path.join(ROOT, "main", "app"), "-o", exe, h, core, face, CLAIM_C, JSON_C]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("COMPILE failed:\n" + r.stderr[-3000:])
    return exe


class Harness:
    def __init__(self, exe):
        self.p = subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                  stderr=subprocess.DEVNULL if QUIET else None)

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


def kvs(**kw):
    return hx("\n".join("%s=%s" % (k, v) for k, v in kw.items()))


HF = "v1.9.3+1a2b3c4"
DAY = 86400
T0 = 20_000 * DAY            # a UTC midnight (2024-10-04), whole days from the epoch
CHECKIN_KEYS = {"firmware", "apps", "freeKb", "telemetry", "holds", "lan"}   # the site's onlyKeys


def tid(i, w=12):
    """A theme id in the device's grammar: <slug>-<token>-<hex12>; w pads the token."""
    return "clock-%s-%012x" % ("t" * w, i)


def site_ok(j):
    """The site's parseCheckinBody/asCheckinThemes, as far as holds goes: true when it parses."""
    if set(j) - CHECKIN_KEYS:
        return False
    if "holds" not in j:
        return True
    h = j["holds"]
    if not isinstance(h, dict) or set(h) - {"firmware", "apps", "themes", "freeKb"}:
        return False
    t = h.get("themes", [])
    if not isinstance(t, list) or len(t) > 64:
        return False
    for e in t:
        if set(e) - {"id", "serial", "faceS"} or not re.fullmatch(r"[a-z0-9_-]{1,64}", e.get("id", "")):
            return False
        if not isinstance(e.get("serial"), int) or not 0 <= e["serial"] <= 0xffffffff:
            return False
        if "faceS" in e and (not isinstance(e["faceS"], int) or not 0 <= e["faceS"] <= 86400):
            return False
    return len({e["id"] for e in t}) == len(t)


def core_checks(exe):
    fails = []

    def ck(name, ok):
        RAN[0] += 1
        if not ok:
            fails.append(name)

    c = Harness(exe)
    try:
        def body(op, **kw):
            r = c.op("%s %s" % (op, kvs(**kw)))
            if r == "BODY -1":
                return None
            m = re.match(r"BODY (\d+) (.*)$", r)
            return (int(m.group(1)), m.group(2)) if m else ("?", r)

        def cj(**kw):
            b = body("C", **kw)
            try:
                return b, json.loads(b[1]) if b else {}
            except ValueError:
                return b, {}

        TEL = dict(tel=1, up=60, resets=1, last="sw", heap=400)

        # ---- the body grammar (§10 Field) -----------------------------------------------------------
        b, j = cj(fw=HF, apps="clock=v1.9.0", themes="clock-wave-8112e546a0fc=7", faces="125", free=20480, **TEL)
        ck("SH body: the exact shape — holds.themes [{id,serial,faceS}] where themes rode, nothing else moved",
           b and list(j) == ["firmware", "apps", "holds", "freeKb", "telemetry"] and
           j["holds"] == {"themes": [{"id": "clock-wave-8112e546a0fc", "serial": 7, "faceS": 125}]} and
           j["apps"] == [{"slug": "clock", "version": "v1.9.0"}] and j["freeKb"] == 20480 and
           j["telemetry"] == {"uptimeS": 60, "resets": 1, "lastReset": "sw", "heapMinKb": 400} and b[0] == len(b[1]))
        ck("SH body: the item keys go id, serial, faceS in that order",
           b and '{"id":"clock-wave-8112e546a0fc","serial":7,"faceS":125}' in b[1])
        ck("SH body: the site's check-in grammar takes it (no top-level themes beside holds)",
           b and site_ok(j) and "themes" not in j)

        b, j = cj(fw=HF, apps="clock=v1.9.0", themes="", faces="", free=1, tel=0)
        ck("SH body: 0 themes held is holds.themes [] (present: the orb holds none)",
           b and j.get("holds") == {"themes": []} and list(j) == ["firmware", "apps", "holds", "freeKb", "telemetry"])

        b, j = cj(fw=HF, apps="clock=v1.9.0", themes="clock-wave-8112e546a0fc=4294967295", faces="0", free=1, tel=0)
        ck("SH body: 1 theme, a measured 0 is sent as 0, the widest serial verbatim",
           b and j.get("holds") == {"themes": [{"id": "clock-wave-8112e546a0fc", "serial": 4294967295, "faceS": 0}]})

        th64 = ";".join("%s=%d@%d" % (tid(i, 2), i, 1000 + i) for i in range(64))
        b, j = cj(fw=HF, apps="clock=v1.9.0", themes=th64, faces=",".join(str(i * 10) for i in range(64)), free=1, **TEL)
        t = j.get("holds", {}).get("themes", [])
        ck("SH body: 64 themes with a small apps list all go, under 4096, the site takes it",
           b and b[0] < 4096 and len(t) == 64 and site_ok(j))
        ck("SH body: each theme's own faceS rides beside its own pair",
           len(t) == 64 and all(e["faceS"] == e["serial"] * 10 for e in t))
        ck("SH body: newest-first — the held themes go newest bake first",
           len(t) == 64 and [e["serial"] for e in t] == list(range(63, -1, -1)))

        b, j = cj(fw=HF, apps="clock=v1.9.0", themes="clock-a-000000000001=1@0;clock-b-000000000002=2@50;"
                  "clock-c-000000000003=3@0;clock-d-000000000004=4@50", faces="1,2,3,4", free=1, tel=0)
        ck("SH body: a tie (or an unstated bake) keeps the card's listing order, the unstated last",
           [e["serial"] for e in j.get("holds", {}).get("themes", [])] == [2, 4, 1, 3])

        big_apps = ";".join("%s%02d=v9999.9999.9999" % ("a" * 30, i) for i in range(32))
        thw = ";".join("%s=%d@%d" % (tid(i, 45), 4294967295 - i, 5000 - i) for i in range(64))
        b, j = cj(fw=HF, apps=big_apps, themes=thw, faces=",".join(["86400"] * 64), free=16777215,
                  lan="192.168.2.50", tel=1, up=4294967295, resets=255, last="brownout", heap=65535)
        t = j.get("holds", {}).get("themes", [])
        ck("SH body: with a large apps list the widest 64 are cut to fit, the body ≤ 4096",
           b and b[0] <= 4095 and 0 < len(t) < 64 and len(j.get("apps", [])) == 32 and site_ok(j))
        ck("SH body: the cut keeps the newest first (a prefix of the newest-first order), whole entries only",
           t and [e["serial"] for e in t] == [4294967295 - i for i in range(len(t))] and
           all(len(e["id"]) == 64 and e["faceS"] == 86400 for e in t))
        ck("SH body: and the tail survives the cut whole",
           list(j) == ["firmware", "apps", "lan", "holds", "freeKb", "telemetry"] and j["freeKb"] == 16777215 and
           j["telemetry"] == {"uptimeS": 4294967295, "resets": 255, "lastReset": "brownout", "heapMinKb": 65535})

        th80 = ";".join("%s=%d@%d" % (tid(i, 2), i, i) for i in range(80))
        b, j = cj(fw=HF, apps="clock=v1.9.0", themes=th80, faces=",".join(["5"] * 80), free=1, tel=0)
        t = j.get("holds", {}).get("themes", [])
        ck("SH body: at most 64 items, and the 64 are the newest of what the card listed",
           len(t) == 64 and [e["serial"] for e in t] == list(range(79, 15, -1)))

        b, j = cj(fw=HF, apps="clock=v1.9.0", themes="clock-a-000000000001=1;clock-b-000000000002=2",
                  faces="-1,-1", free=1, tel=0)
        ck("SH body: faceS omitted when the clock is not synced (never 0 for not measured)",
           j.get("holds") == {"themes": [{"id": "clock-a-000000000001", "serial": 1},
                                         {"id": "clock-b-000000000002", "serial": 2}]} and "faceS" not in b[1])
        b, j = cj(fw=HF, apps="clock=v1.9.0", themes="clock-a-000000000001=1;clock-b-000000000002=2",
                  faces="99999,-7", free=1, tel=0)
        ck("SH body: a faceS past a day is sent as 86400; any negative is not measured",
           j.get("holds", {}).get("themes") == [{"id": "clock-a-000000000001", "serial": 1, "faceS": 86400},
                                                {"id": "clock-b-000000000002", "serial": 2}])

        b, j = cj(fw=HF, apps="clock=v1.9.0", themes="-", faces="", free=20480, **TEL)
        ck("SH body: a card that cannot be listed sends no holds key (absent = did not say), and no themes",
           b and "holds" not in j and "themes" not in j and list(j) == ["firmware", "apps", "freeKb", "telemetry"])

        b, j = cj(fw=HF, apps="clock=v1.9.0", themes='clock-a-000000000001=1;Bad Id=2;we"ird=3;clock-a-000000000001=4;'
                  'clock-c-000000000003=5', faces="10,20,30,40,50", free=1, tel=0)
        ck("SH body: an id outside the grammar is left out, an id twice goes once (the site refuses a twice-named theme)",
           j.get("holds", {}).get("themes") == [{"id": "clock-a-000000000001", "serial": 1, "faceS": 10},
                                                {"id": "clock-c-000000000003", "serial": 5, "faceS": 50}] and site_ok(j))
        ck("SH body: nothing personal — the items carry ids, serials and seconds only",
           all(set(e) <= {"id", "serial", "faceS"} for e in j.get("holds", {}).get("themes", [])))

        ck("SH body: a cap too small for the body is refused, never half-written",
           body("C", cap=40, fw=HF, themes="", faces="", free=1, tel=0) is None)

        # no face arm (the builder's callers that do not pass one): the body is v1.9.2's, byte for byte
        b, j = cj(fw=HF, apps="clock=v1.9.0", themes="clock-a-000000000001=1", free=20480, tel=0)
        ck("SH body: without the face arm the check-in is exactly the old one (top-level themes)",
           j == {"firmware": HF, "apps": [{"slug": "clock", "version": "v1.9.0"}],
                 "themes": [{"id": "clock-a-000000000001", "serial": 1}], "freeKb": 20480, "telemetry": False})

        # the report and session bodies are not touched by the arm
        b = body("B", fw=HF, apps="clock=v1.9.0", themes="clock-a-000000000001=1@9;clock-b-000000000002=2@10",
                 faces="10,20", free=1)
        ck("SH body: the session body ignores the face arm (no faceS, no holds, the card's order)",
           b and json.loads(b[1]).get("themes") == [{"id": "clock-a-000000000001", "serial": 1},
                                                    {"id": "clock-b-000000000002", "serial": 2}] and "faceS" not in b[1])
        b = body("E", fw=HF, apps="clock=v1.9.0", themes="clock-a-000000000001=1@9;clock-b-000000000002=2@10",
                 faces="10,20", free=1)
        ck("SH body: the report's holds ignore the face arm too",
           b and json.loads(b[1]).get("holds", {}).get("themes") == [{"id": "clock-a-000000000001", "serial": 1},
                                                                    {"id": "clock-b-000000000002", "serial": 2}])

        # ---- what is on the glass (T5) -------------------------------------------------------------
        def show(app="clock", isapp=1, cov=0, live="clock", stem="clock-wave-8112e546a0fc", dimmed=0, lit=100, dim=20):
            return c.op("V %s %d %d %s %s %d %d %d" % (app or "-", isapp, cov, live or "-", stem or "-", dimmed, lit, dim))[5:]
        S = "clock-wave-8112e546a0fc"
        ck("T5 its own app showing and the display awake: the theme counts", show() == S)
        ck("T5 dimmed counts", show(dimmed=1) == S)
        ck("T5 dimmed to a level of 0 is off: it does not count", show(dimmed=1, dim=0) == "-")
        ck("T5 lit at a level of 0 is off: it does not count", show(lit=0) == "-")
        ck("T5 behind another app (the theme's app not the one showing) does not count",
           show(app="flights") == "-")
        ck("T5 the shell (the menu) in front does not count", show(app="clock", isapp=0) == "-")
        ck("T5 a carousel, a switch or a card over the glass does not count", show(cov=1) == "-")
        ck("T5 no app on the glass yet does not count", show(app=None) == "-")
        ck("T5 the app showing with no theme drawn (its bare face) counts nothing", show(live=None) == "-")
        ck("T5 a theme of another app still bound while this app shows counts nothing",
           show(app="weather", live="clock") == "-")
        ck("T5 no stem for the drawn theme counts nothing", show(stem=None) == "-")

        # ---- the day's table -----------------------------------------------------------------------
        def tick(ms, utc, id_=S, syn=1):
            return c.op("T %d %d %d %s" % (ms, syn, utc, id_ or "-"))

        def secs(id_=S, utc=T0 + 3600, syn=1):
            return int(c.op("S %d %d %s" % (syn, utc, id_)).split()[1])

        c.op("I")
        tick(1000, T0 + 100)
        for k in range(1, 11):
            tick(1000 + k * 1000, T0 + 100 + k)
        ck("face: counts while on the glass — 10 one-second ticks are 10 s", secs() == 10)
        tick(12000, T0 + 111, id_=None)
        tick(20000, T0 + 119, id_=None)
        ck("face: the first tick off the glass closes the last interval, then nothing accrues",
           secs() == 11)
        tick(21000, T0 + 120)
        tick(21500, T0 + 120)
        tick(22000, T0 + 121)
        tick(22999, T0 + 121)
        ck("face: whole seconds — 1.999 s on the glass reads 1", secs() == 12)
        tick(24000, T0 + 122)
        ck("face: and the sub-second rest is kept, not lost (1.001 s more makes 14)", secs() == 14)
        ck("face: a theme never shown today reads a measured 0 once synced", secs(id_="clock-b-000000000002") == 0)
        ck("face: unsynced reads not measured (-1), never 0", secs(syn=0) == -1)

        c.op("I")
        tick(0, T0 + 10, syn=0)
        tick(5000, T0 + 15, syn=0)
        tick(6000, T0 + 16, syn=1)
        ck("face: nothing is counted while the clock is not synced (and the first synced tick only starts)",
           secs() == 0)
        tick(7000, T0 + 17)
        ck("face: counting starts on the next synced tick", secs() == 1)

        # midnight
        c.op("I")
        tick(0, T0 + DAY - 3)
        tick(2000, T0 + DAY - 1)
        ck("face: before midnight the day holds its seconds", secs(utc=T0 + DAY - 1) == 2)
        tick(5000, T0 + DAY + 2)
        ck("face: the UTC day rolls over — yesterday's seconds are gone, the interval split at midnight",
           secs(utc=T0 + DAY + 2) == 2)
        ck("face: the new day's table holds only what was shown since midnight",
           c.op("N") == "TABLE 1 " + S)
        c.op("I")
        tick(0, T0 + 50, id_="clock-b-000000000002")
        tick(9000, T0 + 59, id_=None)
        tick(10000, T0 + DAY + 5, id_=None)
        ck("face: a day change with nothing on the glass still resets the table",
           secs(id_="clock-b-000000000002", utc=T0 + DAY + 5) == 0 and c.op("N") == "TABLE 0")
        ck("face: a reader a day ahead of the last tick reads 0 for the new day (not yesterday's)",
           secs(id_="clock-b-000000000002", utc=T0 + 2 * DAY + 1) == 0)

        # removed today keeps its seconds; the table is the meter's own, not the card's list
        c.op("I")
        for k in range(31):
            tick(k * 1000, T0 + 10 + k, id_="clock-a-000000000001")
        tick(31000, T0 + 41, id_="clock-b-000000000002")
        tick(32000, T0 + 42, id_=None)
        ck("face: a removed theme keeps today's seconds (the meter does not forget what it earned)",
           secs(id_="clock-a-000000000001") == 31 and secs(id_="clock-b-000000000002") == 1)
        b, j = cj(fw=HF, apps="clock=v1.9.0", themes="clock-a-000000000001=1", faces=c.op("S 1 %d clock-a-000000000001" % (T0 + 50)).split()[1],
                  free=1, tel=0)
        ck("face: and when it comes back to the card it reports them",
           j.get("holds", {}).get("themes") == [{"id": "clock-a-000000000001", "serial": 1, "faceS": 31}])

        # never decreases within a boot
        c.op("I")
        tick(0, T0 + 1000)
        tick(10000, T0 + 1010)
        before = secs(utc=T0 + 1010)
        tick(11000, T0 + 500)           # the clock stepped back within the day
        tick(12000, T0 + 501)
        ok1 = secs(utc=T0 + 501) >= before
        tick(13000, T0 - 100)           # and back over midnight to yesterday
        tick(14000, T0 - 99)
        mid = secs(utc=T0 + 1100)
        tick(15000, T0 + 1101)
        ck("face: never decreases within a boot — a clock stepped back keeps the day's seconds",
           ok1 and mid >= before and secs(utc=T0 + 1101) >= mid)
        ck("face: a clock stepped back to yesterday neither resets nor counts against yesterday",
           secs(utc=T0 - 99) == -1 and c.op("N") == "TABLE 1 " + S)
        c.op("I")
        tick(4294966000, T0 + 10)
        tick(704, T0 + 12)               # the uptime counter wrapped
        ck("face: an uptime wrap is read as the short interval it is", secs() == 2)
        c.op("I")
        tick(0, T0 + 10)
        tick(3600000, T0 + 3610)         # an hour without a tick (the poll stalled)
        ck("face: one tick never credits more than the longest gap a poll may take",
           0 < secs() <= 5)

        # the cap
        c.op("I")
        ms, utc = 0, T0
        tick(ms, utc)
        for _ in range(DAY // 5 + 10):
            ms += 5000; utc += 5
            tick(ms, T0 + DAY - 1 if utc >= T0 + DAY else utc)
        ck("face: capped at 86400 (a whole day, and no more)", secs(utc=T0 + DAY - 1) == 86400)

        # 64 rows, newest-first by last shown
        c.op("I")
        for i in range(65):
            tick(i * 2000, T0 + 2 * i, id_="clock-t-%012x" % i)
        tick(65 * 2000, T0 + 130, id_=None)
        tab = c.op("N").split()
        ck("face: at most 64 rows, newest-first by last shown, the oldest dropped",
           tab[1] == "64" and tab[2] == "clock-t-%012x" % 64 and tab[-1] == "clock-t-%012x" % 1 and
           "clock-t-%012x" % 0 not in tab)
        tick(200000, T0 + 200, id_="clock-t-%012x" % 5)
        tick(201000, T0 + 201, id_=None)
        tab = c.op("N").split()
        ck("face: shown again, a row moves to the front with its seconds",
           tab[2] == "clock-t-%012x" % 5 and secs(id_="clock-t-%012x" % 5, utc=T0 + 201) == 3)
        ck("face: an id longer than the grammar is never stored",
           tick(202000, T0 + 202, id_="x" * 70) == "OK" and "x" * 70 not in c.op("N"))
    finally:
        c.close()
    return fails


def read(*p):
    with open(os.path.join(ROOT, *p)) as f:
        return f.read()


def fn_body(src, sig):
    i = src.find(sig)
    if i < 0:
        return ""
    j = src.find("\n}\n", i)
    return src[i:j + 3]


SOURCES = ["main/net/orb_studio.c", "main/net/orb_face_time.c", "main/net/orb_face_time.h",
           "main/input/input_router.c", "main/CMakeLists.txt", "main/net/orb_face_time_core.c"]


def lint_checks(files):
    fails = []

    def ck(name, ok):
        RAN[0] += 1
        if not ok:
            fails.append(name)

    glue, ft, router, cm = (files["main/net/orb_studio.c"], files["main/net/orb_face_time.c"],
                            files["main/input/input_router.c"], files["main/CMakeLists.txt"])
    ci = fn_body(glue, "static void checkin(void)\n{")
    ck("SH glue: the check-in reads the meter for exactly the themes it gathered",
       re.search(r"orb_face_time_fill\(s_themes, hd\.n_themes, s_face_s\);", ci) is not None)
    ck("SH glue: and hands the numbers to the builder, before the body is built",
       -1 < ci.find("hd.face_s = s_face_s;") < ci.find("orb_studio_core_checkin_body("))
    ck("SH glue: only the check-in carries the face arm (report and session bodies untouched)",
       glue.count("face_s = s_face_s") == 1 and glue.count("orb_face_time_fill(") == 1)
    ck("SH glue: the gather carries each theme's bake time (the newest-first order)",
       "s_themes[n].baked_s = e[i].baked_s;" in glue)
    ck("SH glue: the router's poll feeds the meter on the LVGL task",
       "orb_face_time_poll();" in fn_body(router, "static void poll_timer_cb(lv_timer_t *timer)"))
    ck("SH glue: the meter reads the router, the drawn theme, the dim and the synced clock",
       all(s in ft for s in ("input_router_current()", "orb_theme_live_slug()", "orb_theme_pool_stem(",
                             "idle_dim_dimmed()", "idle_dim_user_level()", "idle_dim_dim_level()",
                             "orb_net_time_synced()", "orb_strip_active()", "theme_strip_active()",
                             "input_router_switching()")))
    ck("SH glue: the table is shared between two tasks only under its lock",
       ft.count("face_lock();") >= 2 and ft.count("face_lock();") == ft.count("face_unlock();"))
    ck("SH glue: nothing personal — the meter never names a theme in a log",
       "ESP_LOG" not in ft)
    ck("SH build: both new files are in the firmware build",
       '"net/orb_face_time_core.c"' in cm and '"net/orb_face_time.c"' in cm)
    return fails


MUTANTS = [
    ("dimmed does not count", FACE, "v->dimmed ? v->dim_pct : v->lit_pct", "v->dimmed ? 0 : v->lit_pct"),
    ("another app in front counts", FACE, "if (!v->app_slug || !v->app_is_app || v->covered) return NULL;",
     "if (!v->app_slug || v->covered) return NULL;"),
    ("covered counts", FACE, "if (!v->app_slug || !v->app_is_app || v->covered) return NULL;",
     "if (!v->app_slug || !v->app_is_app) return NULL;"),
    ("no day reset", FACE, "        f->n = 0;\n", "\n"),
    ("no cap", FACE, "if (e->ms > ORB_FACE_DAY_MS) e->ms = ORB_FACE_DAY_MS;", ""),
    ("unsynced counts as 0", FACE, "    if (!synced || utc_s < 0) return -1;", "    if (!synced || utc_s < 0) return 0;"),
    ("no gap clamp", FACE, "if (dt > ORB_FACE_GAP_MS) dt = ORB_FACE_GAP_MS;", ""),
    ("no newest-first sort", CORE, "if (h->themes[ord[k - 1]].baked_s >= b) break;", "break;"),
    ("faceS sent when not measured", CORE, "        if (fs >= 0) {", "        if (1) {"),
    ("duplicates kept", CORE, "            if (!strcmp(h->themes[ord[k]].id, t->id)) dup = true;", ""),
    ("top-level themes kept beside holds", CORE, "{ arm = *held; arm.n_themes = -1; h = &arm; }", "{ }"),
    ("holds sent for a card that cannot be listed", CORE, "if (held->face_s && held->n_themes >= 0) put_checkin_holds",
     "if (held->face_s) put_checkin_holds"),
]


def run_suite(exe, files):
    return core_checks(exe) + lint_checks(files)


def main():
    files = {p: read(*p.split("/")) if os.path.exists(os.path.join(ROOT, p)) else "" for p in SOURCES}
    try:
        exe = build()
    except RuntimeError as e:
        print(e)
        print("host_face_time_test: FAILED (no compile)")
        return 1
    fails = run_suite(exe, files)
    for f in fails:
        print("FAIL", f)
    if fails:
        print("host_face_time_test: %d FAILED" % len(fails))
        return 1
    print("host_face_time_test: all %d checks pass" % RAN[0])
    if "--mutations" in sys.argv:
        global QUIET
        QUIET = True
        survived = []
        for name, path, old, new in MUTANTS:
            src = open(path).read()
            if src.count(old) != 1:
                print("MUTANT %r: its anchor is not unique in %s (%d)" % (name, path, src.count(old)))
                survived.append(name)
                continue
            mutated = src.replace(old, new)
            try:
                mexe = build(core_src=mutated if path == CORE else None,
                             face_src=mutated if path == FACE else None, strict=False)
                mf = run_suite(mexe, files)
            except RuntimeError:
                print("mutant killed (no compile or the harness died): %s" % name)
                continue
            if mf:
                print("mutant killed: %s (%d checks)" % (name, len(mf)))
            else:
                print("MUTANT SURVIVED: %s" % name)
                survived.append(name)
        if survived:
            print("host_face_time_test: %d mutants survived" % len(survived))
            return 1
        print("host_face_time_test: all %d mutants killed" % len(MUTANTS))
    return 0


if __name__ == "__main__":
    sys.exit(main())
