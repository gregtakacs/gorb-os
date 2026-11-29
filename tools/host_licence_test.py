#!/usr/bin/env python3
"""host_licence_test.py — M1f licences, the pure half (main/sign/orb_licence.c).

The shipped file compiles here with host gcc against IDF's mbedTLS (built once, the
way host_sig_test.py builds it) and main/sign/orb_sig.c, with the TEST-ONLY key list.
Every licence case runs through BOTH the C file and the Python reference
(tools/orbsign.py licence_check), and the load decision is held to the design's
hostile cases (docs/specs/m1f-licence-design.md §5):

  H1 another account, H3 a flipped byte, H4 an untrusted or a release-role key,
  H6 no clock (nothing here reads one), H7 another app, H7b no version named,
  H8 truncated / oversized / trailing / bad base64url / ver 2 / kind 2,
  H9 replay after a withdrawal (the watermark), H10 no holder, plus the vectors in
  tests/fixtures/m1f/ byte for byte (--check-vectors; --gen-vectors rewrites them).

Run:  python3 tools/host_licence_test.py               (rc 0 = pass)
      python3 tools/host_licence_test.py --mutations   (proves the checks bite)
"""
import base64
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "main", "sign", "orb_licence.c")
SIG_C = os.path.join(ROOT, "main", "sign", "orb_sig.c")
FIX = os.path.join(ROOT, "tests", "fixtures")
M1F = os.path.join(FIX, "m1f")
KEYS = os.path.join(FIX, "keys")
TRUSTED = os.path.join(KEYS, "trusted")
PRIVATE = os.path.join(KEYS, "private")

sys.path.insert(0, HERE)
import orbsign          # noqa: E402  the reference
import host_sig_test    # noqa: E402  mbedtls_lib(), gen_key_list()

DRIVER = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "orb_licence.h"

static void hex(const uint8_t *p, size_t n) { for (size_t i = 0; i < n; i++) printf("%02x", p[i]); }

static int verify_text(const char *t, orb_licence_t *l, orb_lic_result_t *r)
{
    uint8_t raw[ORB_LIC_BYTES_MAX + 8];
    size_t n = 0;
    if (strlen(t) > ORB_LIC_TEXT_MAX || !orb_lic_b64url_decode(t, strlen(t), raw, sizeof raw, &n)) {
        *r = ORB_LIC_MALFORMED;
        return 0;
    }
    *r = orb_lic_verify(raw, n, l, orb_trusted_keys, orb_trusted_keys_n);
    return 1;
}

int main(void)
{
    char line[1024];
    while (fgets(line, sizeof line, stdin)) {
        char *a[8] = { 0 };
        int n = 0;
        for (char *p = strtok(line, " \n"); p && n < 8; p = strtok(NULL, " \n")) a[n++] = p;
        if (n == 0) continue;
        if (!strcmp(a[0], "v") && n == 2) {
            orb_licence_t l;
            orb_lic_result_t r;
            verify_text(a[1], &l, &r);
            if (r == ORB_LIC_OK) {
                printf("ok %s ", l.slug); hex(l.holder, 16); printf(" %u ", (unsigned) l.issued);
                hex(l.key_id, 32); printf("\n");
            } else printf("%s\n", orb_lic_result_name(r));
        } else if (!strcmp(a[0], "r") && n == 5) {     /* r SLUG HOLDER|- LICENCE|- MARK|- */
            orb_lic_state_t st;
            memset(&st, 0, sizeof st);
            st.have_holder = strcmp(a[2], "-") && orb_lic_holder_hex(a[2], strlen(a[2]), st.holder);
            if (strcmp(a[3], "-")) { st.have_lic = 1; verify_text(a[3], &st.lic, &st.verdict); }
            if (strcmp(a[4], "-")) { st.have_mark = 1; st.mark = (uint32_t) strtoul(a[4], NULL, 10); }
            printf("%d\n", (int) orb_lic_rule(a[1], &st));
        } else if (!strcmp(a[0], "w") && n == 5) {
            bool have;
            uint32_t w = orb_lic_withdraw_mark(atoi(a[1]), (uint32_t) strtoul(a[2], NULL, 10),
                                               atoi(a[3]), (uint32_t) strtoul(a[4], NULL, 10), &have);
            printf("%d %u\n", have, (unsigned) w);
        } else if (!strcmp(a[0], "k") && n == 3) {
            char k[16];
            orb_lic_nvs_key(a[1][0], a[2], k);
            printf("%s\n", k);
        } else if (!strcmp(a[0], "h") && n == 2) {
            uint8_t h[16];
            if (orb_lic_holder_hex(a[1], strlen(a[1]), h)) { hex(h, 16); printf("\n"); } else printf("bad\n");
        } else if (!strcmp(a[0], "b") && n == 2) {
            uint8_t o[256];
            size_t on = 0;
            if (orb_lic_b64url_decode(a[1], strlen(a[1]), o, sizeof o, &on)) { hex(o, on); printf("\n"); }
            else printf("bad\n");
        } else if (!strcmp(a[0], "p") && n == 5) {    /* p NEW HOLDER|- OLD|- MARK|- */
            orb_lic_state_t st;
            orb_licence_t fresh;
            orb_lic_result_t fr;
            orb_lic_rule_t why;
            memset(&st, 0, sizeof st);
            verify_text(a[1], &fresh, &fr);
            st.have_holder = strcmp(a[2], "-") && orb_lic_holder_hex(a[2], strlen(a[2]), st.holder);
            if (strcmp(a[3], "-")) { st.have_lic = 1; verify_text(a[3], &st.lic, &st.verdict); }
            if (strcmp(a[4], "-")) { st.have_mark = 1; st.mark = (uint32_t) strtoul(a[4], NULL, 10); }
            int put = (int) orb_lic_put_decide(&fresh, &st, &why);
            printf("%d %d\n", put, (int) why);
        } else if (!strcmp(a[0], "rw") && n == 3) {
            const char *w = orb_lic_rule_word((orb_lic_rule_t) atoi(a[1]), atoi(a[2]));
            printf("%s\n", w ? w : "(null)");
        } else printf("?\n");
        fflush(stdout);
    }
    return 0;
}
"""

FAILS = []
CHECKS = [0]


def check(name, ok, detail=""):
    CHECKS[0] += 1
    if not ok:
        FAILS.append("%s%s" % (name, (": " + detail) if detail else ""))


def build(src_text, d):
    libdir, incdir = host_sig_test.mbedtls_lib()
    keys_c = os.path.join(d, "keys.c")
    host_sig_test.gen_key_list(TRUSTED, keys_c)
    lic_c = os.path.join(d, "orb_licence.c")
    with open(lic_c, "w") as f:
        f.write(src_text)
    drv = os.path.join(d, "drv.c")
    with open(drv, "w") as f:
        f.write(DRIVER)
    exe = os.path.join(d, "drv")
    cmd = ["gcc", "-std=c99", "-Wall", "-Wextra", "-Werror", "-O1",
           "-I", os.path.join(ROOT, "main", "sign"), "-I", incdir,
           lic_c, SIG_C, keys_c, drv, "-L", libdir, "-lmbedcrypto", "-o", exe]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        return None, r.stderr[-1500:]
    return exe, ""


class Drv:
    def __init__(self, exe):
        self.p = subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def ask(self, line):
        self.p.stdin.write(line + "\n")
        self.p.stdin.flush()
        return self.p.stdout.readline().strip()

    def close(self):
        self.p.stdin.close()
        self.p.wait(timeout=10)


def priv(name):
    return orbsign.load_private(os.path.join(PRIVATE, name))


def b64(raw):
    return orbsign.b64url(raw)


def py_verify(text):
    try:
        v = orbsign.licence_check(orbsign.b64url_strict(text), orbsign.load_role_keys(TRUSTED))
        return "ok %s %s %d %s" % (v.slug, v.holder.hex(), v.issued, v.key_id.hex())
    except orbsign.Verdict as e:
        return e.word


HA = orbsign.holder_of("account-a")
HB = orbsign.holder_of("account-b")
T0 = 1764400000


def licences():
    """(name, text, expected word) — every structural and trust case."""
    A = priv("TEST-ONLY-app-a.pem")
    good = orbsign.sign_licence(A, "gallery", HA, T0)
    out = [("good", b64(good), "ok"),
           ("good-b-key", b64(orbsign.sign_licence(priv("TEST-ONLY-app-b.pem"), "gallery", HA, T0)), "ok"),
           ("slug-31", b64(orbsign.sign_licence(A, "a" * 31, HA, T0)), "ok"),
           ("slug-1", b64(orbsign.sign_licence(A, "x", HA, 0)), "ok"),
           ("issued-max", b64(orbsign.sign_licence(A, "gallery", HA, 0xFFFFFFFF)), "ok"),
           ("untrusted-key", b64(orbsign.sign_licence(priv("TEST-ONLY-untrusted-app.pem"), "gallery", HA, T0)),
            "untrusted")]
    # a release-role key cannot sign (orbsign refuses), so relabel: the app key's id swapped for
    # a trusted RELEASE key id must still be untrusted, a licence is the app role's alone
    rel_kid = orbsign.key_id_of_der(orbsign.spki_der(priv("TEST-ONLY-release-a.pem")))
    n = good[22]
    out.append(("release-key-id", b64(good[:23 + n] + rel_kid + good[55 + n:]), "untrusted"))
    for off in (0, 1, 2, 6, 21, 23, 23 + n - 1, 23 + n, 55 + n, len(good) - 1):
        b = bytearray(good)
        b[off] ^= 1
        want = "unknown" if off in (0, 1) else "untrusted" if off == 23 + n else "tampered"
        out.append(("flip-%d" % off, b64(bytes(b)), want))
    b = bytearray(good)
    b[22] += 1
    out.append(("slug-len-lies", b64(bytes(b)), "malformed"))
    out.append(("truncated", b64(good[:-1]), "malformed"))
    out.append(("trailing", b64(good + b"\0"), "malformed"))
    out.append(("too-short", b64(good[:ORB_MIN - 1]), "malformed"))
    out.append(("empty", "", "malformed"))
    b = bytearray(good)
    b[0] = 2
    out.append(("ver-2", b64(bytes(b)), "unknown"))
    b = bytearray(good)
    b[1] = 2
    out.append(("kind-2", b64(bytes(b)), "unknown"))
    up = bytearray(good)
    up[23] = ord("G")
    out.append(("slug-upper", b64(bytes(up)), "malformed"))
    t = b64(good)
    out.append(("b64-padding", t + "=", "malformed"))
    out.append(("b64-plus", t.replace("-", "+").replace("_", "/") if ("-" in t or "_" in t) else "+" + t[1:],
                "malformed"))
    odd = b64(orbsign.sign_licence(A, "gallery2", HA, T0))     # 127 bytes: 4 unused bits at the end
    assert len(orbsign.b64url_strict(odd)) % 3 == 1
    alpha = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    out.append(("b64-noncanonical", odd[:-1] + alpha[alpha.index(odd[-1]) | 1], "malformed"))
    out.append(("b64-len-mod-1", t + "A", "malformed"))
    big = orbsign.sign_licence(A, "a" * 31, HA, T0)
    out.append(("oversized-text", b64(big + b"\0" * 60), "malformed"))
    return out, good


ORB_MIN = 120


def run_cases(exe):
    d = Drv(exe)
    cases, good = licences()
    for name, text, want in cases:
        c = d.ask("v " + (text or "''"))   # strtok drops an empty word: '' stands in for it
        p = py_verify(text)
        check("c  licence " + name, c.split()[0] == want, "got %r want %r" % (c, want))
        check("py licence " + name, p.split()[0] == want, "got %r want %r" % (p, want))
        if want == "ok":
            check("c == py " + name, c == p, "%r vs %r" % (c, p))
    g = b64(good)
    ha, hb = HA.hex(), HB.hex()
    other = b64(orbsign.sign_licence(priv("TEST-ONLY-app-a.pem"), "radar", HA, T0))
    bad = b64(bytearray(good)[:-1] + bytes([good[-1] ^ 1]))
    R = {"RUN": 0, "NO_LINK": 1, "NONE": 2, "BAD": 3, "OTHER": 4, "WITHDRAWN": 5}
    rules = [
        ("H10 no holder", "gallery", "-", g, "-", "NO_LINK"),
        ("no holder beats no licence", "gallery", "-", "-", "-", "NO_LINK"),
        ("no licence", "gallery", ha, "-", "-", "NONE"),
        ("good", "gallery", ha, g, "-", "RUN"),
        ("H7b no version: same licence", "gallery", ha, g, "-", "RUN"),
        ("H1 another account", "gallery", hb, g, "-", "OTHER"),
        ("H7 another app's licence", "gallery", ha, other, "-", "BAD"),
        ("H3 tampered stored", "gallery", ha, bad, "-", "BAD"),
        ("H9 replay at the mark", "gallery", ha, g, str(T0), "WITHDRAWN"),
        ("H9 replay below the mark", "gallery", ha, g, str(T0 + 1), "WITHDRAWN"),
        ("re-purchase above the mark", "gallery", ha, g, str(T0 - 1), "RUN"),
        ("mark 0 and issued 0", "x", ha, b64(orbsign.sign_licence(priv("TEST-ONLY-app-a.pem"), "x", HA, 0)), "0",
         "WITHDRAWN"),
        ("bad beats another account", "gallery", hb, bad, "-", "BAD"),
        ("another account beats withdrawn", "gallery", hb, g, str(T0), "OTHER"),
    ]
    for name, slug, h, lic, mark, want in rules:
        got = d.ask("r %s %s %s %s" % (slug, h, lic, mark))
        check("rule " + name, got == str(R[want]), "got %s want %s" % (got, want))
    A = priv("TEST-ONLY-app-a.pem")
    newer = b64(orbsign.sign_licence(A, "gallery", HA, T0 + 10))
    other_h = b64(orbsign.sign_licence(A, "gallery", HB, T0 + 10))
    puts = [   # (name, new, holder, old, mark, put, why): put 0 store, 1 keep, 2 refuse
        ("first licence", g, ha, "-", "-", 0, 0),
        ("no holder", g, "-", "-", "-", 2, 1),
        ("another holder", other_h, ha, "-", "-", 2, 4),
        ("H9 replay at the mark", g, ha, "-", str(T0), 2, 5),
        ("H9 replay below the mark", g, ha, "-", str(T0 + 5), 2, 5),
        ("re-purchase above the mark", newer, ha, "-", str(T0), 0, 0),
        ("same licence again: keep", g, ha, g, "-", 1, 0),
        ("an older one never replaces a newer", g, ha, newer, "-", 1, 0),
        ("a newer one replaces", newer, ha, g, "-", 0, 0),
        ("a good one replaces a bad one", g, ha, bad, "-", 0, 0),
        ("a good one replaces another holder's", newer, ha, b64(orbsign.sign_licence(A, "gallery", HB, T0 + 99)),
         "-", 0, 0),
    ]
    for name, new, h, old, mark, want_put, want_why in puts:
        got = d.ask("p %s %s %s %s" % (new, h, old, mark))
        check("put " + name, got == "%d %d" % (want_put, want_why), "got %r" % got)
    for args, want in [("0 0 0 0", "0 0"), ("0 0 1 5", "1 5"), ("1 9 0 0", "1 9"),
                       ("1 9 1 5", "1 9"), ("1 5 1 9", "1 9"), ("1 0 1 0", "1 0")]:
        got = d.ask("w " + args)
        check("watermark " + args, got == want, "got %r want %r" % (got, want))
    for slug in ("gallery", "a" * 31, "x"):
        import hashlib
        want = "l" + hashlib.sha256(slug.encode()).hexdigest()[:14]
        got = d.ask("k l " + slug)
        check("nvs key " + slug, got == want and len(got) == 15, "got %r" % got)
    check("nvs key watermark prefix", d.ask("k w gallery").startswith("w"))
    for text, want in [(ha, ha), (ha.upper(), "bad"), (ha[:-1], "bad"), (ha + "0", "bad"),
                       ("g" * 32, "bad")]:
        got = d.ask("h " + text)
        check("holder hex %r" % text[:8], got == want, "got %r" % got)
    for text, want in [("AA", "00"), ("AQ", "01"), ("AR", "bad"), ("AAA", "0000"), ("AAAA", "000000"),
                       ("_-8", "ffef"), ("A", "bad"), ("A=", "bad"), ("A+", "bad")]:
        got = d.ask("b " + text)
        check("b64url %r" % text, got == want, "got %r want %r" % (got, want))
    d.close()


def vectors(write):
    """tests/fixtures/m1f/licences.json: what the site's tests check byte for byte."""
    path = os.path.join(M1F, "licences.json")
    if write:
        os.makedirs(M1F, exist_ok=True)
        cases, good = licences()
        doc = {
            "note": "M1f licence vectors (docs/signing.md §6), TEST-ONLY keys only. "
                    "holder = sha256('orb-holder-v1\\n' + account)[0:16].",
            "holders": {"account-a": HA.hex(), "account-b": HB.hex()},
            "licences": [{"name": n, "text": t, "verdict": w} for n, t, w in cases],
            "message": orbsign.licence_message("gallery", HA, T0).decode(),
        }
        with open(path, "w") as f:
            json.dump(doc, f, indent=1, sort_keys=True)
            f.write("\n")
        plain = os.path.join(FIX, "plain.orbapp")
        key = os.path.join(PRIVATE, "TEST-ONLY-app-a.pem")
        orbsign.sign_app(plain, os.path.join(M1F, "paid-a.orbapp"), [key], paid=True)
        orbsign.sign_app(plain, os.path.join(M1F, "free-a.orbapp"), [key])
        return
    doc = json.load(open(path))
    for acct, h in doc["holders"].items():
        check("vector holder " + acct, orbsign.holder_of(acct).hex() == h)
    for v in doc["licences"]:
        check("vector py " + v["name"], py_verify(v["text"]).split()[0] == v["verdict"])
    check("vector message", doc["message"] == orbsign.licence_message("gallery", HA, T0).decode())
    keys = orbsign.load_role_keys(TRUSTED)
    for name, paid in (("paid-a.orbapp", True), ("free-a.orbapp", False)):
        v = orbsign.verify_app(open(os.path.join(M1F, name), "rb").read(), keys)
        check("vector " + name, v.word == "ok" and v.role == 2 and v.paid is paid)
    return doc


def vector_c(exe, doc):
    d = Drv(exe)
    for v in doc["licences"]:
        got = d.ask("v " + (v["text"] or "''"))
        check("vector c " + v["name"], got.split()[0] == v["verdict"], "got %r" % got)
    d.close()


MUTATIONS = [
    ("    if (acc != 0) return false;", "    ;"),
    ("    if (raw[0] != 1 || raw[1] != 1) return ORB_LIC_UNKNOWN;", "    if (raw[0] != 1) return ORB_LIC_UNKNOWN;"),
    ("    if (n != ORB_LIC_FIXED + slen) return ORB_LIC_MALFORMED;", "    ;"),
    ("    if (!orb_lic_slug_ok((const char *) raw + 23, slen)) return ORB_LIC_MALFORMED;", "    ;"),
    ("    if (st == NULL || !st->have_holder) return ORB_LIC_NO_LINK;", "    if (st == NULL) return ORB_LIC_NO_LINK;"),
    ("strcmp(st->lic.slug, slug) != 0) return ORB_LIC_BAD;", "0) return ORB_LIC_BAD;"),
    ("    if (memcmp(st->lic.holder, st->holder, ORB_LIC_HOLDER) != 0) return ORB_LIC_OTHER;", "    ;"),
    ("st->lic.issued <= st->mark) return", "st->lic.issued < st->mark) return"),
    ("    if (have_lic && (!have || issued > w)) { w = issued; have = true; }",
     "    if (have_lic && !have) { w = issued; have = true; }"),
    ("        case ORB_SIG_TAMPERED:  return ORB_LIC_TAMPERED;", "        case ORB_SIG_TAMPERED:  return ORB_LIC_OK;"),
    ("    if (s == NULL || n != 2 * ORB_LIC_HOLDER) return false;", "    if (s == NULL) return false;"),
    ('    { "orb.lic.held-other", "bought on another Orb Studio account" },',
     '    { "orb.lic.held-other", "bought on another account" },'),
    ('    if (form == ORB_LIC_FORM_SENTENCE && r == ORB_LIC_OTHER) stem = "other-account";', "    ;"),
    ("    } else if (st->have_mark && fresh->issued <= st->mark) {", "    } else if (0) {"),
    ("               strcmp(st->lic.slug, fresh->slug) == 0 && st->lic.issued >= fresh->issued) {",
     "               strcmp(st->lic.slug, fresh->slug) == 0) {"),
    ("    } else if (memcmp(fresh->holder, st->holder, ORB_LIC_HOLDER) != 0) {", "    } else if (0) {"),
    ("    } else if (st->have_lic && st->verdict == ORB_LIC_OK &&", "    } else if (st->have_lic &&"),
    ("    if (c >= 'a' && c <= 'f') return c - 'a' + 10;",
     "    if (c >= 'a' && c <= 'f') return c - 'a' + 10;\n    if (c >= 'A' && c <= 'F') return c - 'A' + 10;"),
]


WORDS = os.path.join(ROOT, "main", "net", "words.en.json")


def words_check(src_text):
    """The orb.lic.* rows: the C mirror and the word file agree both ways, byte for byte, and
    each fits where it is shown (held cell 44 B, report sentence 120 B, glass after a 16 B
    title within the 160 B note); no em dash."""
    import re
    c = dict(re.findall(r'\{ "(orb\.lic\.[a-z-]+)", "((?:[^"\\]|\\.)*)" \}', src_text))
    c = {k: json.loads('"%s"' % v) for k, v in c.items()}
    w = {k: v["text"] for k, v in json.load(open(WORDS, encoding="utf-8")).items() if k.startswith("orb.lic.")}
    check("words: the C table and the word file hold the same keys", set(c) == set(w),
          "C only %s, file only %s" % (sorted(set(c) - set(w)), sorted(set(w) - set(c))))
    for k in sorted(set(c) & set(w)):
        check("words: %s byte for byte" % k, c[k] == w[k], "%r vs %r" % (c[k], w[k]))
    for k, v in w.items():
        cap = 44 if ".held-" in k else 160 - 17 if ".glass-" in k else 120
        check("words: %s fits %d bytes" % (k, cap), len(v.encode()) <= cap, "%d bytes" % len(v.encode()))
        check("words: %s has no em dash" % k, "\u2014" not in v)
    for stem in ("no-link", "none", "bad", "other", "withdrawn"):
        for form in ("held-", "glass-"):
            check("words: the %s%s row exists" % (form, stem), "orb.lic.%s%s" % (form, stem) in c)
    for k in ("no-link", "none", "bad", "other-account", "withdrawn", "card-other-orb", "card-damaged"):
        check("words: the %s sentence exists" % k, "orb.lic." + k in c)


def rule_words(exe):
    d = Drv(exe)
    w = {k: v["text"] for k, v in json.load(open(WORDS, encoding="utf-8")).items()}
    for r, stem, sent in ((1, "no-link", "no-link"), (2, "none", "none"), (3, "bad", "bad"),
                          (4, "other", "other-account"), (5, "withdrawn", "withdrawn")):
        for form, key in ((0, "held-" + stem), (1, sent), (2, "glass-" + stem)):
            got = d.ask("rw %d %d" % (r, form))
            check("rule word %d/%d" % (r, form), got == w["orb.lic." + key], "got %r" % got)
    check("rule word RUN is none", d.ask("rw 0 0") == "(null)")
    d.close()


def one_run(src_text, doc):
    FAILS.clear()
    words_check(src_text)
    with tempfile.TemporaryDirectory() as d:
        exe, err = build(src_text, d)
        if exe is None:
            FAILS.append("build: " + err)
            return False
        run_cases(exe)
        rule_words(exe)
        if doc is not None:
            vector_c(exe, doc)
    return not FAILS


def main(argv):
    if "--gen-vectors" in argv:
        vectors(True)
        print("host_licence_test: wrote", os.path.join(M1F, "licences.json"))
    doc = vectors(False)
    src = open(SRC).read()
    ok = one_run(src, doc)
    for f in FAILS:
        print("FAIL", f)
    if not ok:
        print("host_licence_test: %d checks, %d failed" % (CHECKS[0], len(FAILS)))
        return 1
    print("host_licence_test: %d checks, 0 failed" % CHECKS[0])
    if "--mutations" in argv:
        caught = 0
        for a, b in MUTATIONS:
            if src.count(a) != 1:
                print("mutant anchor missing or repeated: %r" % a[:60])
                return 1
            bit = not one_run(src.replace(a, b), None)
            caught += bit
            print("%s mutant %r" % ("caught" if bit else "MISSED", a.strip()[:60]))
        print("%d/%d mutants caught" % (caught, len(MUTATIONS)))
        if caught != len(MUTATIONS):
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
