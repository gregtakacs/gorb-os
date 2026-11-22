#!/usr/bin/env python3
"""
Header-name parity tests for the K2 signing set (docs/specs/k2-design.md §4, bench finding F1).

The firmware's gate once read X-Orb-Body-SHA256 and X-Orb-Signature while the design doc, Orb
Manager's internal/orbauth, orbfake, the Python SDK, the bench signer and the orb's own page all
sent X-Orb-Body and X-Orb-Sig, so every signed request from a real client got 401 bad_signature
from a real orb. Every live check had used orbfake (Go), which shares Orb Manager's names; this
suite closes that hole by reading the names, the canonical field order and the labels out of the
SOURCE TEXT of every implementation and comparing them against each other and against §4 (part A),
and by driving SDK-signed requests through the firmware's own gate_collect() and the real
orb_auth_check() (part B): the C core decides on struct fields, the names live only in
gate_collect(), and that mapping is the half that broke.

Usage:
  python3 tools/host_auth_names_test.py                  # parts A and B
  python3 tools/host_auth_names_test.py --root DIR       # the same, every source read from DIR
  python3 tools/host_auth_names_test.py --mutations      # each planted fault must be caught
  python3 tools/host_auth_names_test.py --replay FILE.json
      seeds the driver from FILE.json and runs every request in it through the lifted gate;
      one line per request, exit 0 only when every one of them passed.

Nothing here needs a device, an IDF tree, a Go toolchain or the network: python3, a C compiler
and the repo are enough. The build happens in a tempfile.mkdtemp() directory and is removed; the
repo is never written to.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FAILURES = []
CHECKS = [0]

ROLES = ["caller", "boot", "time", "nonce", "body", "sig"]        # §4's six headers
CANON = ["label", "method", "target", "body", "time", "nonce", "boot", "caller"]
LABELS = ["GORB-CODE-1", "GORB-PAIR-1", "GORB-WRAP-1", "GORB-HMAC-1"]
BEARER = "orbk_"

FILES = {
    "net": "main/net/orb_net.c",
    "authc": "main/net/orb_auth.c",
    "authh": "main/net/orb_auth.h",
    "crypto": "main/net/orb_crypto.c",
    "jsonc": "main/app/orb_json.c",
    "jsonh": "main/app/orb_json.h",
    "page": "main/net/settings.html",
    "go": "tools/orb-manager/internal/orbauth/orbauth.go",
    "fake": "tools/orb-manager/internal/orbfake/auth.go",
    "py": "apps/sdk/orbauth.py",
    "bench": "tools/bench/orbsign.py",
    "doc": "docs/specs/k2-design.md",
}


def check(ok, msg):
    CHECKS[0] += 1
    if not ok:
        FAILURES.append(msg)
        print("  FAIL: %s" % msg)
    return bool(ok)


def find_cc():
    for c in ([os.environ["CC"]] if os.environ.get("CC") else []) + ["cc", "gcc", "clang"]:
        if shutil.which(c):
            return c
    return None


def texts(root):
    """Every source this suite reads, as one dict a mutation can patch in memory."""
    out = {}
    for key, rel in FILES.items():
        with open(os.path.join(root, rel), encoding="utf-8") as f:
            out[key] = f.read()
    out["__root__"] = root
    return out


def section(doc, head):
    """One '## ' section of the design doc, by its heading prefix."""
    m = re.search(r"^## %s[^\n]*\n(.*?)(?=^## |\Z)" % re.escape(head), doc, re.M | re.S)
    return m.group(1) if m else ""


def fn_body(text, sig):
    """The DEFINITION that starts with `sig` through its closing brace, or None. Lifted verbatim
    the way the other host suites lift: a renamed or moved function fails by name, never a
    silent pass over an empty region."""
    i = text.find(sig)
    while i >= 0:
        eol = text.find("\n", i)
        line = text[i:eol] if eol >= 0 else text[i:]
        if not re.sub(r"/\*.*?\*/", "", line).rstrip().endswith(";"):   # a prototype, not a body
            j = re.compile(r"\n}").search(text, i)
            return text[i:j.end()] if j else None
        i = text.find(sig, i + 1)
    return None


def order_by_tokens(block, mapping):
    """The order the roles appear in, by each token's first offset in the block; None when a
    token is gone. Position, not regex alternation, is what reads an order."""
    found = {}
    for needle, role in mapping:
        i = block.find(needle)
        if i < 0:
            return None
        found[role] = i
    return [role for _, role in sorted((i, r) for r, i in found.items())]


def py_fn(text, sig):
    """The `def` starting with `sig` through the next top-level one. A python function in a
    module is bounded by column 0, not by a brace, so fn_body's rule cannot be its rule."""
    i = text.find(sig)
    if i < 0:
        return None
    j = re.compile(r"\n(?=\w*def |\w*class |@)").search(text, i + 1)
    return text[i:j.start() if j else len(text)]


def role_of(name):
    """The role of a wire name: X-Orb-Body and X-Orb-Body-SHA256 are both the body header."""
    return name[len("X-Orb-"):].split("-")[0].lower()


def one_impl(role, who, got, docn):
    """One role of one implementation against the doc: a missing header fails, and a name that
    drifted out of the design fails with both spellings on the line."""
    check(got == docn.get(role),
          "header %s: %s says %r, %s §4 says %r" % (role, who, got, FILES["doc"], docn.get(role)))


# ================================================== part A: the six header names, role by role
def a_doc_headers(sec):
    """§4's own bullet list: the contract everything else is checked against."""
    names = {}
    for m in re.finditer(r"^- `(X-Orb-[^:`\s]+): ", sec, re.M):
        names.setdefault(role_of(m.group(1)), m.group(1))
    check(sorted(names) == sorted(ROLES),
          "k2-design.md §4 lists %d signed headers, not the six: %r" % (len(names), sorted(names.values())))
    return names


def a_c_headers(t, docn):
    """The firmware: the reads in gate_collect, role = the orb_auth_req_t field each value
    lands in. This mapping is the half that broke, so it is read from the function itself."""
    collect = fn_body(t["net"], "static void gate_collect(")
    check(collect is not None,
          "no definition of 'static void gate_collect' in %s — the firmware's header reads "
          "cannot be found at all" % FILES["net"])
    cn = {}
    for field, name in re.findall(r'rq->(\w+)\s*=\s*gate_hdr\(\w+\s*,\s*"([^"]+)"', collect or ""):
        cn.setdefault(field, name)
    for role in ROLES:
        one_impl(role, FILES["net"], cn.get(role), docn)
    return cn


def a_page_headers(t, docn):
    """The orb's own page: the headers dict the signer fills."""
    signer = fn_body(t["page"], "function orbSign(url, opt, body) {")
    check(signer is not None,
          "no 'function orbSign' in %s — the page's signer cannot be found at all" % FILES["page"])
    pn = {}
    for name in re.findall(r'headers\["(X-Orb-[^"]+)"\]\s*=', signer or ""):
        pn.setdefault(role_of(name), name)
    for role in ROLES:
        one_impl(role, FILES["page"], pn.get(role), docn)


def a_go(t, docn):
    """Orb Manager: one Names slice, and every read of the set through Names[i]."""
    gm = re.search(r"var Names = \[\]string\{([^}]*)\}", t["go"])
    check(gm is not None, "no 'var Names = []string{...}' in %s" % FILES["go"])
    gl = re.findall(r'"([^"]+)"', gm.group(1)) if gm else []
    check(len(gl) == 6, "orbauth.go's Names holds %d entries, not the six: %r" % (len(gl), gl))
    gn = dict(zip(ROLES, gl))                     # the documented order is §4's listed order
    for role in ROLES:
        one_impl(role, FILES["go"] + " Names", gn.get(role), docn)
    idx = set(int(n) for n in re.findall(r"Headers\.Get\(Names\[(\d)\]\)", t["go"]))
    check(set(range(6)) <= idx,
          "orbauth.go's gate never reads Names%r — a header read outside the slice can drift "
          "from it unseen" % sorted(set(range(6)) - idx))
    stray = sorted({lit for lit in re.findall(r'"(X-Orb-[A-Za-z0-9-]*)"', t["go"]) if lit not in gl})
    check(not stray, "%s spells %r as a literal outside the Names slice" % (FILES["go"], stray))
    fdir = os.path.join(t["__root__"], os.path.dirname(FILES["fake"]))
    for rel in sorted(f for f in os.listdir(fdir) if f.endswith(".go") and not f.endswith("_test.go")):
        with open(os.path.join(fdir, rel), encoding="utf-8") as f:
            src = f.read()
        lit = sorted({m.group(1) for m in
                      re.finditer(r'\.(?:Headers|Header)\.Get\("(X-Orb-[A-Za-z0-9-]*)"', src)})
        check(not lit, "internal/orbfake/%s reads %r by a literal of its own instead of going "
                       "through orbauth, which is how a second set of names is born" % (rel, lit))


def a_py(t, docn):
    """The SDK: the keys of the dict sign() returns."""
    fn = py_fn(t["py"], "def sign(")
    check(fn is not None, "no 'def sign(' in %s" % FILES["py"])
    yn = {}
    for name in re.findall(r'"(X-Orb-[^"]+)":', fn or ""):
        yn.setdefault(role_of(name), name)
    for role in ROLES:
        one_impl(role, FILES["py"] + " sign()", yn.get(role), docn)


def a_bench(t):
    """The bench signer: no names of its own — it signs through the SDK, and the proof is that
    the module code (stripped of docstrings and comments) never spells a header."""
    check("orbauth.sign(" in t["bench"],
          "%s no longer signs through orbauth.sign(, so its headers are its own invention again"
          % FILES["bench"])
    code = re.sub(r'""".*?"""', "", t["bench"], flags=re.S)
    code = re.sub(r"#[^\n]*", "", code)
    lit = sorted({m.group(0) for m in re.finditer(r"X-Orb-[A-Za-z0-9-]+", code)})
    check(not lit, "%s spells %r in code, outside docstrings and comments" % (FILES["bench"], lit))


# ============================================ part A: the canonical string's field order
def a_canonical(t, sec):
    """Eight lines, five spellings of their order. Position decides: each role is found by a
    token that occurs once, and the offsets of the tokens are the order."""
    orders = {}

    so = fn_body(t["authc"], "static void sign_of(")
    check(so is not None, "no 'static void sign_of' in %s — the C core's canonical order is "
                          "unreadable" % FILES["authc"])
    if so:
        cmap = {"up": "method", "target": "target", "body": "body", "time_s": "time",
                "nonce": "nonce", "boot": "boot", "caller": "caller"}
        toks = re.findall(r"hmac_line\(&h, (\w+),", so)
        orders["C sign_of"] = ["label"] + [cmap.get(x, "?") for x in toks]
        check("orb_hmac_update(&h, SIG_LABEL," in so,
              "%s: sign_of does not open by hashing SIG_LABEL, so its canonical has no label line"
              % FILES["authc"])

    gc = fn_body(t["go"], "func Canonical(")
    check(gc is not None and "strings.Join" in (gc or ""),
          "no 'func Canonical' joining a list in %s" % FILES["go"])
    if gc and "strings.Join" in gc:
        orders["Go Canonical"] = order_by_tokens(gc[gc.index("strings.Join"):], [
            ("SigPrefix", "label"), ("ToUpper(method)", "method"), ("target,", "target"),
            ("bodyHex,", "body"), ("FormatInt(t, 10)", "time"), ("nonceHex,", "nonce"),
            ("bootHex,", "boot"), ("callerHex,", "caller")])

    pc = py_fn(t["py"], "def canonical(")
    check(pc is not None and ".join(" in (pc or ""),
          "no 'def canonical(' joining a tuple in %s" % FILES["py"])
    if pc and ".join(" in pc:
        orders["Python canonical"] = order_by_tokens(pc[pc.index(".join("):], [
            ("SIG_PREFIX", "label"), (".upper()", "method"), ("target.encode", "target"),
            ("body_sha_hex.encode", "body"), ("str(time_s)", "time"),
            ("nonce_hex.encode", "nonce"), ("boot_hex.encode", "boot"),
            ("caller_hex.encode", "caller")])

    pi = t["page"].find("canonical: function")
    pj = t["page"].find(".join", pi) if pi >= 0 else -1
    check(pi >= 0 and pj > pi, "no OA.canonical joining an array in %s" % FILES["page"])
    if pi >= 0 and pj > pi:
        orders["page OA.canonical"] = order_by_tokens(t["page"][pi:pj], [
            ('"GORB-HMAC-1"', "label"), ("String(method)", "method"), ("String(target)", "target"),
            ("String(bodyHex)", "body"), ("String(t)", "time"), ("String(nonceHex)", "nonce"),
            ("String(bootHex)", "boot"), ("String(callerHex)", "caller")])

    dm = re.search(r"```\n(GORB-[A-Z0-9-]+)\n([^`]*?)```", sec)
    check(dm is not None, "%s §4 has no fenced canonical block to read" % FILES["doc"])
    if dm:
        seq = ["label"]
        for ln in dm.group(2).strip("\n").split("\n"):
            m = re.match(r"<X-Orb-([A-Za-z]+) value>", ln)
            if m:
                seq.append(m.group(1).lower())
            elif ln.startswith("<METHOD"):
                seq.append("method")
            elif ln.startswith("<request-target"):
                seq.append("target")
        orders[FILES["doc"] + " §4"] = seq
        check(dm.group(1) == LABELS[3],
              "%s §4's block opens with %r, the signature label is %r"
              % (FILES["doc"], dm.group(1), LABELS[3]))

    check(len(orders) == 5,
          "only %d of the five canonical orders could be read: %r" % (len(orders), sorted(orders)))
    for who in sorted(orders):
        check(orders[who] == CANON,
              "canonical order: %s says %r, §4 says %r" % (who, orders[who], CANON))


# ======================================= part A: the labels and the bearer key's prefix
def a_labels(t, sec):
    """One alphabet shared by five places: the four labels, and the prefix a bearer token has."""
    cl = dict(re.findall(r'#define\s+(\w+_LABEL)\s+"([A-Z0-9-]+)"', t["authc"]))
    for key, want in zip(("CODE", "PAIR", "WRAP", "SIG"), LABELS):
        check(cl.get(key + "_LABEL") == want,
              "%s: %s_LABEL is %r, §3 says %r" % (FILES["authc"], key, cl.get(key + "_LABEL"), want))
    n = re.search(r"orb_hmac_update\(&h, SIG_LABEL, (\d+)\)", t["authc"])
    check(n is not None and int(n.group(1)) == len(LABELS[3]),
          "%s: sign_of hashes the label with length %r, not its own %d bytes, so the first line "
          "of every canonical string is off by that many"
          % (FILES["authc"], n.group(1) if n else "nothing", len(LABELS[3])))
    cb = re.search(r'memcmp\(tok, "([a-z_]+)", (\d+)\)', t["authc"])
    check(cb is not None and cb.group(1) == BEARER and int(cb.group(2)) == len(BEARER),
          "%s: the bearer token is not compared to %r with its own length (%r)"
          % (FILES["authc"], BEARER, cb.groups() if cb else "nothing"))

    gl = dict(re.findall(r"(CodeLabel|PairLabel|WrapLabel|SigPrefix|BearerPrefix)\s*=\s*\"([^\"]+)\"",
                         t["go"]))
    for key, want in zip(("CodeLabel", "PairLabel", "WrapLabel", "SigPrefix"), LABELS):
        check(gl.get(key) == want, "%s: %s is %r, §3 says %r" % (FILES["go"], key, gl.get(key), want))
    check(gl.get("BearerPrefix") == BEARER,
          "%s: BearerPrefix is %r, §5 says %r" % (FILES["go"], gl.get("BearerPrefix"), BEARER))

    pl = dict(re.findall(r"(CODE_LABEL|PAIR_LABEL|WRAP_LABEL|SIG_PREFIX) = b\"([^\"]+)\"", t["py"]))
    for key, want in zip(("CODE_LABEL", "PAIR_LABEL", "WRAP_LABEL", "SIG_PREFIX"), LABELS):
        check(pl.get(key) == want, "%s: %s is %r, §3 says %r" % (FILES["py"], key, pl.get(key), want))
    pb = re.search(r'BEARER_PREFIX = "([^"]+)"', t["py"])
    check(pb is not None and pb.group(1) == BEARER,
          "%s: BEARER_PREFIX is %r, §5 says %r" % (FILES["py"], pb.group(1) if pb else "nothing", BEARER))

    q = dict(("LBL_" + k, v) for k, v in
             re.findall(r'LBL_(CODE|PAIR|WRAP)\s*=\s*"([A-Z0-9-]+)"', t["page"]))
    for key, want in zip(("LBL_CODE", "LBL_PAIR", "LBL_WRAP"), LABELS):
        check(q.get(key) == want, "%s: %s is %r, §3 says %r" % (FILES["page"], key, q.get(key), want))
    # the page has no bearer of its own (§5 is a caller's door), but its canonical opens with the
    # label, and that is where its spelling lives: checked through the block above and here.
    dm = re.search(r"canonical: function[^{]*\{\s*return \[\"([^\"]+)\"", t["page"])
    check(dm is not None and dm.group(1) == LABELS[3],
          "%s: OA.canonical opens with %r, the signature label is %r"
          % (FILES["page"], dm.group(1) if dm else "nothing", LABELS[3]))

    for want in LABELS:
        check(want in t["doc"], "%s is spelled nowhere in %s, which is where §3 says it"
              % (want, FILES["doc"]))


def run_a(t):
    """Everything static: names, order, labels. The part --mutations plants faults in."""
    sec = section(t["doc"], "4. Signed requests")
    check(bool(sec), "no '## 4. Signed requests' section in %s — there is no contract to check "
                     "an implementation against" % FILES["doc"])
    docn = a_doc_headers(sec)
    a_c_headers(t, docn)
    a_page_headers(t, docn)
    a_go(t, docn)
    a_py(t, docn)
    a_bench(t)
    a_canonical(t, sec)
    a_labels(t, sec)


# ===================================================== part B: the gate, compiled and driven
# The driver hosts orb_auth.c, orb_crypto.c and orb_json.c and runs whole requests through the
# gate_hdr() and gate_collect() lifted VERBATIM from main/net/orb_net.c: the names live only in
# that lifted text, so the only honest read of them is to compile it and send bytes. The stubs
# below stand in for esp_http_server (a case-insensitive header table, as the real one is) and
# for the firmware's globals; __LIFTED_*__ lines take the function texts as found, and nothing
# else here decides a name. The pipe protocol is the one tools/host_auth_test.py established.
DRIVER_C = r"""
/* Compiled gate-parity driver for tools/host_auth_names_test.py. One verb line in, one answer
   line out; values that may hold a space travel hex-encoded, answers split on ";". */
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#include "orb_auth.h"

/* ---- what esp_http_server.h and orb_net.c's own file scope would give us ------------------ */
#define HTTPD_MAX_URI_LEN 4096
#define CONFIG_HTTPD_MAX_URI_LEN HTTPD_MAX_URI_LEN  /* the sdkconfig name orb_net.c uses since a495548d */
#define HTTP_GET 1
#define HTTP_POST 3
#define ESP_OK 0
#define NET_GATE_AP_IP "192.168.4.1"

typedef struct httpd_req {
    int method;                    /* HTTP_GET / HTTP_POST, as the firmware reads it */
    const char *uri;               /* the request-target exactly as sent */
    size_t content_len;
    struct { char name[64]; char value[512]; } hdr[16];
    int nhdr;
} httpd_req_t;

static size_t strlcpy(char *dst, const char *src, size_t cap)   /* glibc may or may not have one */
{
    size_t n = strlen(src);
    if (cap) {
        memcpy(dst, src, n < cap - 1 ? n : cap - 1);
        dst[n < cap - 1 ? n : cap - 1] = '\0';
    }
    return n;
}

static int hdr_find(const httpd_req_t *r, const char *name)   /* case-insensitive, like the real one */
{
    int i;
    for (i = 0; i < r->nhdr; i++)
        if (strcasecmp(r->hdr[i].name, name) == 0)
            return i;
    return -1;
}
static int httpd_req_get_hdr_value_len(const httpd_req_t *r, const char *name)
{
    int i = hdr_find(r, name);
    return i < 0 ? -1 : (int)strlen(r->hdr[i].value);
}
static int httpd_req_get_hdr_value_str(const httpd_req_t *r, const char *name, char *val, size_t len)
{
    int i = hdr_find(r, name);
    if (i < 0 || len == 0) return -1;
    strlcpy(val, r->hdr[i].value, len);
    return ESP_OK;
}

/* The globals gate_collect reads, settable by verb. The macros stand where the real file has
   its defines and the C library has its clock — the lifted text cannot change. */
static char s_gate_nonce[80];
static bool s_setup_boot;
static char s_ip[64] = "192.168.1.7";
static bool s_ap_up;
static char g_mdns[64] = "orb-test.local";
static unsigned g_port = 80;
static long long g_now = 1700000000, g_us = 1700000000LL * 1000000;
#define CONFIG_ORB_NET_HTTPD_PORT (g_port)
#define time(x) (g_now)
#define esp_timer_get_time() (g_us)
static const char *orb_mdns_hostname(void) { return g_mdns; }

__LIFTED_GATE_HDR__

__LIFTED_GATE_COLLECT__

/* ---- the core, seeded exactly as tools/host_auth_test.py seeds it ------------------------- */
static orb_auth_t A;
static uint8_t RQ[8192];
static size_t RQ_N, RQ_I;
static void rng_pop(uint8_t *out, size_t n)
{
    size_t i;
    for (i = 0; i < n; i++) out[i] = RQ_N ? RQ[RQ_I++ % RQ_N] : (uint8_t)(i + 1);
}

static char S0[64], S1[1024];
static void reset(void) { S0[0] = '0'; S0[1] = 0; S1[0] = 0; }
static void emit(void) { printf("%s|%s|\n", S0, S1); fflush(stdout); }
static void say(const char *fmt, ...)
{
    va_list ap;
    reset();
    va_start(ap, fmt);
    vsnprintf(S1, sizeof S1, fmt, ap);
    va_end(ap);
    emit();
}

static char LN[70000];
static char *TK[96];
static int NT, TI;
static int next_verb(void)
{
    size_t l;
    char *s;
    if (!fgets(LN, sizeof LN, stdin)) return 0;
    l = strlen(LN);
    while (l && (LN[l - 1] == '\n' || LN[l - 1] == '\r')) LN[--l] = 0;
    s = LN;
    NT = 0;
    while (*s && NT < 96) {
        char *sp = strchr(s, ' ');
        TK[NT++] = s;
        if (!sp) break;
        *sp = 0;
        s = sp + 1;
    }
    TI = 1;
    return 1;
}
static const char *T(void) { return TI < NT ? TK[TI++] : ""; }
static const char *TK_(void)            /* "-" is the line's spelling of an empty argument */
{
    const char *t = T();
    return t && strcmp(t, "-") == 0 ? "" : t;
}
static long long LL(void) { return TI < NT ? strtoll(TK[TI++], NULL, 10) : 0; }
static size_t unhex(const char *h, uint8_t *o, size_t cap)
{
    size_t n = strlen(h) / 2, i;
    if (n > cap) n = cap;
    for (i = 0; i < n; i++) {
        const char a = h[2 * i], b = h[2 * i + 1];
        int hi = a >= 'a' ? a - 'a' + 10 : a - '0', lo = b >= 'a' ? b - 'a' + 10 : b - '0';
        o[i] = (uint8_t)((hi << 4) | (lo & 15));
    }
    return n;
}
static void tohex(const uint8_t *b, size_t n, char *o)
{
    size_t i;
    for (i = 0; i < n; i++) sprintf(o + 2 * i, "%02x", b[i]);
    o[2 * n] = 0;
}

static void v_cable(void)
{
    char name[64], id[17], sec[65];
    const char *nak;
    size_t n = unhex(T(), (uint8_t *)name, sizeof name - 1);
    name[n] = '\0';
    g_now = LL();
    nak = orb_auth_cable_pair(&A, name, g_now, id, sec);
    say(nak ? "%s" : "%s %s", nak ? nak : id, nak ? "" : sec);
}

/* The verb that matters: a whole request, headers and body bytes, through the lifted gate.
   Answers "<status>;<code>;<caller>"; a pass whose body does not hash to what the signature
   promised answers "401;body_mismatch;-1". On the firmware that mismatch surfaces as the
   handler's bad_request (orb_gate_recv fails the read); refused either way, and here it is
   said at the gate, where the comparison happens. */
static void v_req(void)
{
    static httpd_req_t r;
    static char uri[HTTPD_MAX_URI_LEN + 1];
    orb_auth_req_t rq;
    orb_auth_verdict_t v;
    orb_auth_body_t bd;
    uint8_t body[4096];
    const char *m = T();
    const char *tgt = T();
    size_t l = strlen(tgt), bl;
    int want;
    int i;

    memset(&r, 0, sizeof r);
    r.method = !strcmp(m, "GET") ? HTTP_GET : !strcmp(m, "POST") ? HTTP_POST : -1;
    memcpy(uri, tgt, l < sizeof uri - 1 ? l : sizeof uri - 1);
    uri[l < sizeof uri - 1 ? l : sizeof uri - 1] = '\0';
    r.uri = uri;
    bl = unhex(TK_(), body, sizeof body);
    r.content_len = bl;
    want = (int)LL();
    for (i = 0; i < want && i < 16; i++) {
        l = unhex(TK_(), (uint8_t *)r.hdr[i].name, sizeof r.hdr[i].name - 1);
        r.hdr[i].name[l] = '\0';
        l = unhex(TK_(), (uint8_t *)r.hdr[i].value, sizeof r.hdr[i].value - 1);
        r.hdr[i].value[l] = '\0';
        r.nhdr++;
    }
    gate_collect(&r, &rq);
    orb_auth_check(&A, &rq, &v);
    if (v.status == 0 && v.body_armed && r.content_len > 0) {
        orb_auth_body_arm(&bd, v.body_want, r.content_len);
        if (!orb_auth_body_feed(&bd, body, bl)) {
            say("401;body_mismatch;-1");
            return;
        }
    }
    say("%d;%s;%d", v.status, v.code ? v.code : "pass", v.caller);
}

int main(void)
{
    while (next_verb()) {
        const char *w = TK[0];
        reset();
        if (!strcmp(w, "push")) {
            RQ_N = unhex(T(), RQ, sizeof RQ);
            RQ_I = 0;
            say("%u", (unsigned)RQ_N);
        } else if (!strcmp(w, "init")) {
            orb_auth_init(&A, rng_pop);
            tohex(A.boot, 16, S1);
            emit();
        } else if (!strcmp(w, "cable")) v_cable();
        else if (!strcmp(w, "now")) { g_now = LL(); g_us = g_now * 1000000; say("%lld", g_now); }
        else if (!strcmp(w, "port")) { g_port = (unsigned)LL(); say("%u", g_port); }
        else if (!strcmp(w, "ip")) {
            size_t l = unhex(T(), (uint8_t *)s_ip, sizeof s_ip - 1);
            s_ip[l] = '\0';
            say("%s", s_ip);
        } else if (!strcmp(w, "mdns")) {
            size_t l = unhex(T(), (uint8_t *)g_mdns, sizeof g_mdns - 1);
            g_mdns[l] = '\0';
            say("%s", g_mdns);
        } else if (!strcmp(w, "apup")) { s_ap_up = LL() != 0; say("%d", (int)s_ap_up); }
        else if (!strcmp(w, "setupboot")) { s_setup_boot = LL() != 0; say("%d", (int)s_setup_boot); }
        else if (!strcmp(w, "req")) v_req();
        else if (!strcmp(w, "bye")) break;
        else say("unknown verb %s", w);
    }
    return 0;
}
"""

CC = find_cc()


def hx(b):
    return b.hex() if isinstance(b, (bytes, bytearray)) else str(b).encode().hex()


class Pipe:
    """The driver as a subprocess: one verb line in, three fields out (host_auth_test's shape)."""

    def __init__(self, exe):
        self.p = subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def v(self, *args):
        line = " ".join("-" if a is None or a == "" else str(a) for a in args)
        self.p.stdin.write(line + "\n")
        self.p.stdin.flush()
        got = self.p.stdout.readline()
        if not got:
            raise SystemExit("the gate driver stopped answering after: %s" % line[:120])
        f = got.rstrip("\n").split("|")
        while len(f) < 3:
            f.append("")
        return f[0], f[1], f[2]

    def close(self):
        try:
            self.p.stdin.write("bye\n")
            self.p.stdin.close()
        except OSError:
            pass
        try:
            self.p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.p.kill()


def build_driver(t, d):
    """Lift gate_hdr and gate_collect verbatim into the driver and compile it against the core.
    A firmware refactor that renames or reshapes them fails here by name, not by silence."""
    hdr = fn_body(t["net"], "static bool gate_hdr(")
    col = fn_body(t["net"], "static void gate_collect(")
    check(hdr is not None, "%s: no definition of 'static bool gate_hdr' to lift into the driver"
          % FILES["net"])
    check(col is not None, "%s: no definition of 'static void gate_collect' to lift into the driver"
          % FILES["net"])
    if not hdr or not col:
        return None
    src = DRIVER_C.replace("__LIFTED_GATE_HDR__", hdr).replace("__LIFTED_GATE_COLLECT__", col)
    check("gate_hdr(req" in col, "%s: gate_collect no longer reads its headers through gate_hdr, "
                                 "so the driver would test the wrong function" % FILES["net"])
    cpath = os.path.join(d, "gate_names_driver.c")
    exe = os.path.join(d, "gate_names_driver")
    with open(cpath, "w", encoding="utf-8") as f:
        f.write(src)
    root = t["__root__"]
    cmd = ([CC, "-std=c99", "-Wall", "-Wextra", "-Werror", "-O1",
            "-I", os.path.join(root, "main/net"), "-I", os.path.join(root, "main/app"),
            "-o", exe, cpath,
            os.path.join(root, "main/net/orb_auth.c"),
            os.path.join(root, "main/net/orb_crypto.c"),
            os.path.join(root, "main/app/orb_json.c")])
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode:
        tail = " / ".join(p.stderr.splitlines()[:2])
    else:
        tail = ""
    return exe if check(p.returncode == 0,
                        "the lifted gate does not compile as the driver wants it: %s" % tail) else None


def drive(exe, root, boot, idb, secb, now):
    """Seed one driver: rng queue, init, clock, and a cable pairing that becomes the manager
    caller. Cable pairing fixes the kind (§3), so a replay file's own kind carries no weight."""
    p = Pipe(exe)
    p.v("push", hx(boot + idb + secb))
    got = p.v("init")[1]
    check(got == boot.hex(), "the driver's boot id is %r, the seeded %r did not come out"
          % (got, boot.hex()))
    p.v("now", now)
    ans = p.v("cable", hx("Gate-Cell"), now)[1]
    want = "%s %s" % (idb.hex(), secb.hex())
    if not check(ans == want, "cable pairing gave %r, expected id and secret %r" % (ans, want)):
        return p, None, None, None
    return p, idb.hex(), secb.hex(), boot.hex()


def signed_headers(sdk, secret, method, target, body, tsec, nonce, boot, cid, rename=None,
                   lower=False):
    """The SDK's own six headers for one request, optionally renamed (the pre-fix firmware's
    names) or spelled lower-case (the wire says header names are case-insensitive)."""
    h = dict(sdk.sign(secret, method, target, body, tsec, nonce, boot, cid))
    if rename:
        h = {rename.get(k, k): v for k, v in h.items()}
    if lower:
        h = {k.lower(): v for k, v in h.items()}
    return h


def greq(p, method, target, headers, body=b""):
    args = ["req", method, target, hx(body), str(len(headers))]
    for k, v in headers.items():
        args += [hx(k), hx(v)]
    return p.v(*args)[1]          # "status;code;caller"


def verdict(s):
    f = s.split(";")
    return (int(f[0]), f[1], int(f[2])) if len(f) == 3 else (None, s, None)


def load_sdk(root):
    sys.path.insert(0, os.path.join(root, "apps/sdk"))
    try:
        import orbauth
        return orbauth
    except ImportError as e:
        check(False, "the SDK in %s does not import: %s" % (FILES["py"], e))
        return None


BOOTB = bytes.fromhex("21" * 16)
IDB = bytes.fromhex("a1b2c3d4e5f60718")
SECB = bytes.fromhex("3b" * 32)
NOW = 1700000000
STA_IP, MDNS, PORT = "192.168.1.7", "orb-test.local", 80
OLD_NAMES = {"X-Orb-Body": "X-Orb-Body-SHA256", "X-Orb-Sig": "X-Orb-Signature"}

NN = [0]


def nonce():
    NN[0] += 1
    return "%032x" % NN[0]


def hdrs(host, extra=None):
    h = {"Host": host}
    h.update(extra or {})
    return h


def run_b(t):
    """The live half: the SDK signs, the lifted gate collects, and the real core decides."""
    if not check(CC is not None, "no C compiler found: the gate cannot be built, so part B "
                                 "cannot run at all"):
        return
    d = tempfile.mkdtemp(prefix="orb-names-gate-")
    try:
        exe = build_driver(t, d)
        if not exe:
            return
        p, cid, secret, boot = drive(exe, t["__root__"], BOOTB, IDB, SECB, NOW)
        sdk = load_sdk(t["__root__"])
        if cid and sdk is not None:
            b_checks(p, sdk, cid, secret, boot)
        p.close()
    finally:
        shutil.rmtree(d, ignore_errors=True)


def b_checks(p, sdk, cid, secret, boot):
    """What bench F1 was, plus the edges around it. Every expectation is the driver's own answer."""
    sec = bytes.fromhex(secret)
    gt = "/api/v1/sd/ls?path=%2Fmaps"          # §4's own example target, and a gated one

    st, code, _ = verdict(greq(p, "GET", gt, hdrs(MDNS)))
    check((st, code) == (401, "unpaired"),
          "an unsigned GET on a gated route answered %s %s: the gate is not gating, so every "
          "pass below would be vacuous" % (st, code))

    st, code, caller = verdict(greq(p, "GET", gt, hdrs(MDNS, signed_headers(
        sdk, sec, "GET", gt, b"", NOW, nonce(), boot, cid))))
    check((st, code) == (0, "pass"), "a GET signed by the SDK through the lifted gate: %s %s, "
                                     "expected 0 pass — this is bench finding F1 end to end" % (st, code))
    check(caller == 0, "the passing request was attributed to caller %d, not the paired slot 0" % caller)

    body = b'{"tz":"UTC"}'
    st, code, _ = verdict(greq(p, "POST", "/api/v1/config", hdrs(MDNS, signed_headers(
        sdk, sec, "POST", "/api/v1/config", body, NOW, nonce(), boot, cid)), body))
    check((st, code) == (0, "pass"), "a POST with a body signed by the SDK: %s %s, expected 0 pass"
          % (st, code))

    # The bug itself: the same valid signature, sent under the pre-fix wire names, must not pass.
    st, code, _ = verdict(greq(p, "GET", gt, hdrs(MDNS, signed_headers(
        sdk, sec, "GET", gt, b"", NOW, nonce(), boot, cid, rename=OLD_NAMES))))
    check((st, code) == (401, "bad_signature"),
          "a request sent with X-Orb-Body-SHA256 and X-Orb-Signature was answered %s %s: the "
          "gate must not answer to the old names" % (st, code))

    st, code, _ = verdict(greq(p, "GET", gt, hdrs(MDNS, signed_headers(
        sdk, sec, "GET", gt, b"", NOW, nonce(), boot, cid, lower=True))))
    check((st, code) == (0, "pass"), "the six headers in lower case (the wire does not care): "
                                     "%s %s, expected 0 pass" % (st, code))

    # One header longer than gate_collect's buffer must count as absent, never as a prefix:
    # an absent caller is 401 unpaired, while a truncated one would reach the signature step.
    big = signed_headers(sdk, sec, "GET", gt, b"", NOW, nonce(), boot, cid)
    big["X-Orb-Caller"] = "a" * 100
    st, code, _ = verdict(greq(p, "GET", gt, hdrs(MDNS, big)))
    check((st, code) == (401, "unpaired"), "a 100-char X-Orb-Caller (41-buffer) answered %s %s: "
                                           "it must be treated as absent, which is 401 unpaired"
          % (st, code))

    # A body that changed after signing: the signature is good for what it hashed, the gate
    # passes, and the body itself refuses at the feed. The driver's own verdict here is
    # "401 body_mismatch"; the firmware reaches the same refusal through the handler's
    # bad_request path, which the driver cannot host. That observed code is the expectation.
    swapped = b'{"tz":"UTD"}'
    st, code, _ = verdict(greq(p, "POST", "/api/v1/config", hdrs(MDNS, signed_headers(
        sdk, sec, "POST", "/api/v1/config", body, NOW, nonce(), boot, cid)), swapped))
    check((st, code) == (401, "body_mismatch"),
          "a POST whose body changed one byte after signing: %s %s, expected 401 body_mismatch"
          % (st, code))


# ============================== part C: --replay FILE.json — a capture through the lifted gate
def c_replay(path, t):
    """One capture file: seeding, then every request exactly as the file has its headers.
    Exit 0 when all passed, 1 when any was refused, 2 when the file itself is unusable."""
    try:
        with open(path, encoding="utf-8") as f:
            r = json.load(f)
        caller, boot, now = r["caller"], r["boot"], int(r["now"])
        idb = bytes.fromhex(caller["id"])
        secb = bytes.fromhex(caller["secret"])
        bootb = bytes.fromhex(boot)
        reqs = r["requests"]
        if len(idb) != 8 or len(secb) != 32 or len(bootb) != 16 or not isinstance(reqs, list):
            raise ValueError("caller id/secret must be 16/64 hex and boot 32, requests a list")
    except (ValueError, KeyError, TypeError, AssertionError, OSError) as e:
        print("replay: %s is not a usable capture: %s" % (path, e))
        return 2
    if not check(CC is not None, "no C compiler found: the replay cannot be built"):
        return 1
    d = tempfile.mkdtemp(prefix="orb-names-replay-")
    try:
        exe = build_driver(t, d)
        if exe is None:
            return 1
        p, cid, secret, bt = drive(exe, t["__root__"], bootb, idb, secb, now)
        if cid is None:
            p.close()
            return 1
        p.v("now", now)
        p.v("port", int(r.get("port", PORT)))
        p.v("ip", hx(r.get("sta_ip", STA_IP).encode()))
        p.v("mdns", hx(r.get("mdns_host", MDNS).encode()))
        refused = 0
        for q in reqs:
            body = bytes.fromhex(q.get("body_hex") or "")
            st, code, _ = verdict(greq(p, q["method"], q["target"], dict(q["headers"]), body))
            print("%s %s -> %s %s" % (q["method"], q["target"], st, code))
            check(st == 0, "the replayed %s %s was refused: %s %s" % (q["method"], q["target"],
                                                                      st, code))
            refused += st != 0
        p.close()
        return 1 if refused else 0
    finally:
        shutil.rmtree(d, ignore_errors=True)


# ================================= --mutations: every planted fault must make the suite fail
def swap_two(text, a, b):
    """Swap two exact snippets, both of which must occur exactly once — a mutation that did not
    apply is a broken test, not a caught fault."""
    for s in (a, b):
        if text.count(s) != 1:
            raise AssertionError("%d copies of %r, need exactly one" % (text.count(s), s[:40]))
    i, j = text.find(a), text.find(b)
    lo, hi = min(i, j), max(i, j)
    a2, b2 = (a, b) if lo == i else (b, a)
    return text[:lo] + b2 + text[lo + len(a2):hi] + a2 + text[hi + len(b2):]


MUTATIONS = [
    ("the C gate drifts X-Orb-Sig to the old name", "net",
     lambda s: swap_one(s, '"X-Orb-Sig"', '"X-Orb-Signature"')),
    ("the page's signer drifts X-Orb-Body to the old name", "page",
     lambda s: swap_one(s, 'headers["X-Orb-Body"] = bodyHex',
                        'headers["X-Orb-Body-SHA256"] = bodyHex')),
    ("orbauth.go's Names drifts one entry", "go",
     lambda s: swap_one(s, '"X-Orb-Time"', '"X-Orb-Timestamp"')),
    ("the SDK's sign() returns one drifted key", "py",
     lambda s: swap_one(s, '"X-Orb-Sig": hmac.new', '"X-Orb-Signature": hmac.new')),
    ("sign_of hashes nonce before boot", "authc",
     lambda s: swap_two(s, "    hmac_line(&h, nonce, strlen(nonce));",
                        "    hmac_line(&h, boot, strlen(boot));")),
    ("Go's Canonical joins body where time goes", "go",
     lambda s: swap_two(s, "\t\tbodyHex,", "\t\tstrconv.FormatInt(t, 10),")),
    ("the page's pairing label drifts", "page",
     lambda s: swap_one(s, 'LBL_CODE = "GORB-CODE-1"', 'LBL_CODE = "GORB-CODE-2"')),
    ("sign_of hashes the label with the wrong length", "authc",
     lambda s: swap_one(s, "orb_hmac_update(&h, SIG_LABEL, 11)",
                        "orb_hmac_update(&h, SIG_LABEL, 12)")),
]


def swap_one(text, a, b):
    if text.count(a) != 1:
        raise AssertionError("%d copies of %r, need exactly one" % (text.count(a), a[:40]))
    return text.replace(a, b)


def run_mutations(t):
    """Each fault weakens one in-memory copy of the sources; the static part must notice every
    one. Nothing is written to disk and no build runs: the faults are text, the witness is text."""
    n0 = len(FAILURES)
    run_a(t)
    base = len(FAILURES) - n0
    caught = 0
    for name, key, patch in MUTATIONS:
        mut = dict(t)
        try:
            mut[key] = patch(mut[key])
        except AssertionError as e:
            check(False, "mutation %r did not apply: %s" % (name, e))
            continue
        n1 = len(FAILURES)
        run_a(mut)
        if len(FAILURES) > n1:
            caught += 1
        else:
            FAILURES[:] = FAILURES[:n1]
            check(False, "mutation %r passed the suite unnoticed: the test does not read what "
                         "it claims to read" % name)
    print("mutations: %d of %d caught" % (caught, len(MUTATIONS)))
    return caught == len(MUTATIONS) and base == 0


# ============================================================ how the whole thing runs
def main():
    args = sys.argv[1:]
    root = ROOT
    if "--root" in args:
        i = args.index("--root")
        if i + 1 >= len(args):
            print("--root wants a directory")
            sys.exit(2)
        root = args[i + 1]
    try:
        t = texts(root)
    except OSError as e:
        print("%s: cannot read the sources of %r: %s" % (sys.argv[0], root, e))
        sys.exit(2)
    if "--replay" in args:
        i = args.index("--replay")
        if i + 1 >= len(args):
            print("--replay wants a capture file")
            sys.exit(2)
        rc = c_replay(args[i + 1], t)
        if rc == 2:                                   # unusable capture: one line, and out
            sys.exit(2)
        print("host_auth_names_test: %d checks, %d failed" % (CHECKS[0], len(FAILURES)))
        sys.exit(rc)
    if "--mutations" in args:
        ok = run_mutations(t)
        # In this mode the printed FAIL lines are the catches themselves: the verdict is the
        # line above them, and the exit is 0 exactly when every planted fault was one.
        print("host_auth_names_test: %d checks, %d failed" % (CHECKS[0], len(FAILURES)))
        sys.exit(0 if ok else 1)
    run_a(t)
    run_b(t)
    print("host_auth_names_test: %d checks, %d failed" % (CHECKS[0], len(FAILURES)))
    sys.exit(1 if FAILURES else 0)


if __name__ == "__main__":
    main()
