#!/usr/bin/env python3
"""host_photo_http_test.py — what the gallery's routes are handed, pinned before a handler runs.

gal3-design §5's route parsing (`main/gallery/orb_photo_req.[ch]`): the query string, the
name and part rules, the body gate, the JPEG head, the crop POST's JSON body, the list's row.
Everything here is what the network sends, so everything here is hostile input: the design §8
rows marked step 3 are checks below, and the mutant list is what the guards are worth. Steps 4
and 5 (the handlers, through a fixture) extend this same file; part 1 is the pure half, which
is where a bad `%2F` or a `1e999` must die — a card call has not happened yet by then.

    python3 tools/host_photo_http_test.py              # all checks, ends "0 failed"
    python3 tools/host_photo_http_test.py --mutations  # every mutant must bite; rc 0 = all did

The shipped `orb_photo_req.c` is compiled VERBATIM beside the shipped `orb_photo_fmt.c` (whose
`gal_photo_name_ok` the name rule is) and `orb_json.c` (whose tokenizer the crop body goes
through) — not copies of them — with `-Werror -fsanitize=address,undefined`, next to the driver
below, which speaks a line protocol over stdin: python holds the references, the C answers, and
the two must agree. Names, queries and bodies travel percent-encoded and byte dumps hex, so a
space, a comma, a NUL or a `%` survives the trip (plan ruling 20's names carry all four, and the
v1 page learned what an over-generous decoder costs: it decoded `%2C` and the device did not).
"""
import os
import random
import re
import struct
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = lambda *a: os.path.join(ROOT, *a)
REQ_C, REQ_H = P("main", "gallery", "orb_photo_req.c"), P("main", "gallery", "orb_photo_req.h")
FMT_C, JSON_C = P("main", "gallery", "orb_photo_fmt.c"), P("main", "app", "orb_json.c")
TREE_C, RULES_C = P("main", "gallery", "orb_photo_tree.c"), P("main", "page", "orb_page_rules.c")
for _p in (REQ_C, REQ_H, FMT_C, JSON_C):
    if not os.path.exists(_p):
        sys.exit("missing " + _p + " — the checks below have no fallback")

INC = [P("main", "gallery"), P("main", "art"), P("main", "app"), P("main", "sd")]

fails = 0
checks = 0
EXTRA = {}
FIRST = {}                      # the first red check of this run, for the mutant report


def check(cond, what):
    global checks, fails
    checks += 1
    if not cond:
        fails += 1
        print("FAIL  " + what)
        if EXTRA.get("line"):
            print("      << " + str(EXTRA["line"])[:400])
        FIRST.setdefault("why", what)
        FIRST.setdefault("line", EXTRA.get("line"))


# ---------------------------------------------------------------------------------------
# The driver: one line in, one line out. Every byte-string argument is percent-encoded and
# every byte-string answer comes back the same way, with %XX for anything the protocol itself
# uses (' ', '&', '=', '%', ';' and '-'): '-' alone therefore means "no argument".
# ---------------------------------------------------------------------------------------
DRIVER_A = r"""
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "orb_json.h"
#include "orb_photo_req.h"

/* Design §5's contract, pinned where a renumber cannot pass unnoticed: this driver stops
 * compiling the moment one of the header's numbers or enum values moves. */
_Static_assert(GAL_Q_OK == 0 && GAL_Q_MISSING == 1 && GAL_Q_TWICE == 2 && GAL_Q_BAD_ESCAPE == 3 &&
               GAL_Q_BAD_NAME == 4, "design §5's gal_qerr_t");
_Static_assert(GAL_PART_NONE == -1 && GAL_PART_ORIG == 0 && GAL_PART_PREVIEW == 1 &&
               GAL_PART_CROP == 2, "design §5's gal_part_t");
_Static_assert(GAL_BODY_OK == 0 && GAL_BODY_CHUNKED == 1 && GAL_BODY_NO_LENGTH == 2 &&
               GAL_BODY_TOO_LARGE == 3, "design §5's gal_body_t");
_Static_assert(GAL_CB_OK == 0 && GAL_CB_AUTO == 1 && GAL_CB_BAD_JSON == 2 &&
               GAL_CB_NOT_OBJECT == 3 && GAL_CB_UNKNOWN == 4 && GAL_CB_DUPLICATE == 5 &&
               GAL_CB_MISSING == 6 && GAL_CB_BAD_VALUE == 7, "design §5's gal_cb_t");
_Static_assert(GAL_CROP_BODY_MAX == 256 && ORB_GAL_NAME_MAX == 56 && ORB_GAL_KEY_HEX == 12,
               "design §5's body cap and design §4's caps");
_Static_assert(GAL_PENDING == 0 && GAL_READY == 1 && GAL_UNSUP == 2 && GAL_FAILED == 3 &&
               GAL_PARKED == 4, "index.bin's status column, design §4");
_Static_assert(GAL_R_NONE == 0 && GAL_R_NOT_JPEG == 1 && GAL_R_PROGRESSIVE == 2 &&
               GAL_R_UNSUPPORTED_JPEG == 3 && GAL_R_TOO_SMALL == 4 && GAL_R_READ == 5 &&
               GAL_R_TRUNC == 6 && GAL_R_WRITE == 7, "design §4's reasons");

static uint8_t blob[1 << 18];
static size_t blob_n;                     /* the byte count the last argument decoded to */

static int hexv(int c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

static size_t unhex(const char *s, uint8_t *out, size_t cap)
{
    size_t n = 0;
    while (s[0] && s[1]) {
        const int a = hexv(s[0]), b = hexv(s[1]);
        if (a < 0 || b < 0) break;
        if (n < cap) out[n++] = (uint8_t)(a << 4 | b);
        s += 2;
    }
    return n;
}

/* protocol: '-' is no argument; otherwise decode every %XX in place and report the length */
static char *arg_in(char *s)
{
    blob_n = 0;
    if (!s || !*s || !strcmp(s, "-")) return (char *)"";
    char *o = s;
    for (const char *i = s; *i; i++) {
        if (*i == '%' && hexv(i[1]) >= 0 && hexv(i[2]) >= 0) {
            *o++ = (char)(hexv(i[1]) * 16 + hexv(i[2]));
            i += 2;
        } else {
            *o++ = *i;
        }
        blob_n++;
    }
    *o = 0;
    return s;
}

/* the answer side: %XX for anything the line protocol or a JSON quote could misread */
static void out_pct(const char *s, size_t n)
{
    for (size_t i = 0; i < n; i++) {
        const unsigned char c = (unsigned char)s[i];
        if ((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') ||
            c == '.' || c == '_' || c == '{' || c == '}' || c == ':' || c == ',') putchar(c);
        else printf("%%%02X", c);
    }
}

static uint32_t fbits(float f) { uint32_t u; memcpy(&u, &f, 4); return u; }
"""

DRIVER_B = r"""
static void print_crop(const gal_crop_t *c, int trusted)
{
    /* A refusal leaves the struct as the caller left it, and reading an out-of-range _Bool is
     * itself undefined: print the byte only when the call says it holds one. */
    unsigned char autobyte = 0;
    memcpy(&autobyte, &c->auto_crop, 1);
    printf(" %" PRIu32 " %08x %08x %08x %d %d", c->size, fbits(c->cx), fbits(c->cy),
           fbits(c->zoom), c->rot, trusted ? (int)autobyte : -1);
}

int main(void)
{
    setvbuf(stdout, NULL, _IONBF, 0);            /* one answer per request, no buffering */
    static char line[1 << 20];
    while (fgets(line, sizeof line, stdin)) {
        if (!strchr(line, '\n') && strlen(line) == sizeof line - 1) {
            int c2;                                          /* a request too long to read: */
            while ((c2 = getchar()) != '\n' && c2 != EOF) {}  /* drain it, do not desync */
            continue;
        }
        char *p = line;
        while (*p == ' ') p++;
        char *cmd = strsep(&p, " \n");
        if (!cmd || !*cmd) continue;
        if (!strcmp(cmd, "quit")) break;

        if (!strcmp(cmd, "api")) {
            printf("api %d %d %u %u %u %u %u\n", GAL_CROP_BODY_MAX, ORB_GAL_NAME_MAX,
                   gal_part_cap(GAL_PART_ORIG), gal_part_cap(GAL_PART_PREVIEW),
                   gal_part_cap(GAL_PART_CROP), gal_part_cap(GAL_PART_NONE),
                   (unsigned)ORB_JSON_KEY_MAX);
        } else if (!strcmp(cmd, "qraw")) {
            const long cap = strtol(strsep(&p, " \n"), NULL, 10);
            char *key = arg_in(strsep(&p, " \n"));
            char *q = arg_in(strsep(&p, " \n"));
            char *buf = malloc((size_t)cap ? (size_t)cap : 1u);
            const int rc = gal_q_raw(q, key, buf, (size_t)cap);
            printf("qraw %d ", rc);
            if (rc == 1) out_pct(buf, strlen(buf)); else putchar('-');
            putchar('\n');
            free(buf);
        } else if (!strcmp(cmd, "dec")) {
            const long cap = strtol(strsep(&p, " \n"), NULL, 10);
            char *in = arg_in(strsep(&p, " \n"));
            char *buf = malloc((size_t)cap ? (size_t)cap : 1u);
            const bool ok = gal_pct_decode(in, buf, (size_t)cap);
            printf("dec %d ", (int)ok);
            if (ok) out_pct(buf, strlen(buf)); else putchar('-');
            putchar('\n');
            free(buf);
        } else if (!strcmp(cmd, "name")) {
            char *q = arg_in(strsep(&p, " \n"));
            char out[ORB_GAL_NAME_MAX];
            memset(out, 0x7C, sizeof out);
            const gal_qerr_t e = gal_q_name(q, out);
            printf("name %d ", (int)e);
            if (e == GAL_Q_OK) out_pct(out, strlen(out)); else putchar('-');
            printf(" %d\n", (int)(out[0] != 0x7C));
        } else if (!strcmp(cmd, "uname")) {
            printf("uname %d\n", (int)gal_upload_name_ok(arg_in(strsep(&p, " \n"))));
        } else if (!strcmp(cmd, "part")) {
            printf("part %d\n", (int)gal_q_part(arg_in(strsep(&p, " \n"))));
        } else if (!strcmp(cmd, "gate")) {
            const unsigned long long n = strtoull(strsep(&p, " \n"), NULL, 10);
            const int te = atoi(strsep(&p, " \n"));
            const unsigned long long cap = strtoull(strsep(&p, " \n"), NULL, 10);
            printf("gate %d\n", (int)gal_body_gate((size_t)n, te != 0, (size_t)cap));
        } else if (!strcmp(cmd, "jhead")) {
            blob_n = unhex(strsep(&p, " \n"), blob, sizeof blob);
            printf("jhead %d\n", (int)gal_jpeg_head_ok(blob, blob_n));
        } else if (!strcmp(cmd, "crop")) {
            char *body = arg_in(strsep(&p, " \n"));      /* %00 survives: blob_n is the length */
            const size_t n = blob_n;
            gal_crop_t c;
            memset(&c, 0x3C, sizeof c);
            const char *field = NULL;
            const gal_cb_t r = gal_crop_body(body, n, &c, &field);
            gal_crop_t zero;
            memset(&zero, 0x3C, sizeof zero);
            const int dirty = (memcmp(&c, &zero, sizeof c) != 0);
            printf("crop %d ", (int)r);
            if (field && *field) out_pct(field, strlen(field)); else putchar('-');
            print_crop(&c, dirty);
            printf(" %d\n", dirty);
        } else if (!strcmp(cmd, "abody")) {            /* gal8-3: want body -> rc seen n f t */
            const unsigned want = (unsigned)strtoul(strsep(&p, " \n"), NULL, 10);
            char *body = arg_in(strsep(&p, " \n"));
            const size_t n = blob_n;
            gal_album_body_t b;
            memset(&b, 0x3C, sizeof b);
            const gal_ab_t r = gal_album_body(body, n, want, &b);
            printf("abody %d %u ", (int)r, b.seen);
            const char *f3[3] = { b.name, b.from, b.to };
            for (int i = 0; i < 3; i++) {
                const size_t l = strnlen(f3[i], ORB_GAL_NAME_MAX);
                if (l == ORB_GAL_NAME_MAX) printf("!");          /* not terminated: a bug */
                else if (l == 0) putchar('-');
                else out_pct(f3[i], l);
                putchar(i < 2 ? ' ' : '\n');
            }
        } else if (!strcmp(cmd, "esc")) {
            const long cap = strtol(strsep(&p, " \n"), NULL, 10);
            char *s = arg_in(strsep(&p, " \n"));
            char *buf = malloc((size_t)cap ? (size_t)cap : 1u);
            const size_t len = gal_json_esc(s, buf, (size_t)cap);
            printf("esc %zu ", len);
            if (len) out_pct(buf, len); else putchar('-');
            putchar('\n');
            free(buf);
        } else if (!strcmp(cmd, "word")) {
            char *w = strsep(&p, " \n");
            char *vs = strsep(&p, " \n");
            const long v = strtol(vs ? vs : "0", NULL, 10);
            const int r = (w && *w == 'r');
            const char *s = r ? gal_reason_word((uint8_t)v) : gal_status_word((uint8_t)v);
            printf("word %c %ld ", r ? 'r' : 's', v);
            if (*s) out_pct(s, strlen(s)); else putchar('-');   /* reason 0 is the empty word */
            putchar('\n');
        } else if (!strcmp(cmd, "row")) {
            const int first = atoi(strsep(&p, " \n"));
            const long cap = strtol(strsep(&p, " \n"), NULL, 10);
            gal_row_t row;
            memset(&row, 0, sizeof row);
            strncpy(row.name, arg_in(strsep(&p, " \n")), ORB_GAL_NAME_MAX - 1);
            row.size = (uint32_t)strtoul(strsep(&p, " \n"), NULL, 10);
            char *kk = strsep(&p, " \n");
            strncpy(row.key, kk ? kk : "", ORB_GAL_KEY_HEX);
            row.status = (uint8_t)atoi(strsep(&p, " \n"));
            row.reason = (uint8_t)atoi(strsep(&p, " \n"));
            row.fails = (uint8_t)atoi(strsep(&p, " \n"));
            gal_crop_ent_t ent;
            memset(&ent, 0, sizeof ent);
            char *cs = strsep(&p, " \n");
            const gal_crop_ent_t *cp = NULL;
            if (cs && *cs && strcmp(cs, "-")) {
                char *f[5] = { 0 };
                int nf = 0;
                for (f[nf++] = cs; nf < 5 && *cs; cs++)
                    if (*cs == ',') { *cs = 0; f[nf++] = cs + 1; }
                ent.crop.size = (uint32_t)strtoul(f[0], NULL, 10);
                ent.crop.rot = atoi(f[4]);
                uint32_t b;
                b = (uint32_t)strtoul(f[1], NULL, 16); memcpy(&ent.crop.cx, &b, 4);
                b = (uint32_t)strtoul(f[2], NULL, 16); memcpy(&ent.crop.cy, &b, 4);
                b = (uint32_t)strtoul(f[3], NULL, 16); memcpy(&ent.crop.zoom, &b, 4);
                strcpy(ent.name, row.name);
                cp = &ent;
            }
            char *buf = malloc((size_t)cap ? (size_t)cap : 1u);
            const size_t len = gal_list_row(&row, cp, first != 0, buf, (size_t)cap);
            printf("row %zu ", len);
            if (len) out_pct(buf, len); else putchar('-');
            putchar('\n');
            free(buf);
        } else if (!strcmp(cmd, "nulls")) {
            char buf[16];
            char nbuf[ORB_GAL_NAME_MAX];
            gal_crop_t c;
            const char *field = (const char *)0x1;        /* must be set to "" by a refusal */
            memset(buf, 0x5A, sizeof buf);
            const int a0 = gal_q_raw(NULL, "name", buf, sizeof buf);
            const int a1 = gal_q_raw("name=a", NULL, buf, sizeof buf);
            const int a2 = gal_q_raw("name=a", "name", NULL, sizeof buf);
            const int a3 = (int)gal_pct_decode(NULL, buf, sizeof buf);
            const int a4 = (int)gal_pct_decode("%20", buf, 0);
            const int a5 = (int)gal_q_name(NULL, nbuf);
            const int a6 = (int)gal_upload_name_ok(NULL);
            const int a7 = (int)gal_q_part(NULL);
            const int a8 = (int)gal_jpeg_head_ok(NULL, 4);
            const int a9 = (int)gal_crop_body(NULL, 0, &c, &field);
            const int a10 = (int)gal_crop_body("", 0, &c, &field);
            const int a11 = (int)gal_json_esc(NULL, buf, sizeof buf);
            const int a12 = (int)gal_list_row(NULL, NULL, true, buf, sizeof buf);
            printf("nulls %d %d %d %d %d %d %d %d %d %d %d %d %d %d %d\n", a0, a1, a2, a3, a4, a5,
                   a6, a7, a8, a9, a10, a11, a12, (int)(buf[0] == 0x5A),
                   (int)(field != NULL && *field == '\0'));
        } else {
            printf("? unknown command %s\n", cmd ? cmd : "");
        }
    }
    return 0;
}
"""




class Driver:
    """One child process, one request per line."""

    def __init__(self, binary):
        self.p = subprocess.Popen([binary], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, bufsize=0, text=True)
        self.stderr_text = ""

    def ask(self, line):
        self.p.stdin.write(line + "\n")
        self.p.stdin.flush()
        r = self.p.stdout.readline()
        if not r:
            raise SystemExit("the driver died on: " + line[:80])
        if r.startswith("? "):
            raise SystemExit("unknown command: " + line[:60] + "  <<  " + r[:120])
        return r.rstrip("\n")

    def close(self):
        try:
            self.p.stdin.write("quit\n")
            self.p.stdin.flush()
        except (BrokenPipeError, ValueError):
            pass
        self.p.stdout.read()
        self.p.wait()


# ---------------------------------------------------------------------------------------
# The references, in python. Where the C answers, this decides: the query model below is
# written from design §5's words and the name rule from plan ruling 20, not from the .c.
# ---------------------------------------------------------------------------------------
SAFE = set(b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._{}:,")
NAME_MAX = 55                       # ruling 20: index.bin's field, minus its NUL
RAW_MAX = 3 * NAME_MAX              # design §5: a name's raw form past 3 * 55 is refused
BAD_CHARS = set(b'/\\:*?"<>|')


def pe(b):
    """protocol: percent-encode, with '-' escaped too (it means "no argument" to the driver)"""
    if isinstance(b, str):
        b = b.encode()
    return "".join(chr(c) if c in SAFE else "%%%02X" % c for c in b)


def pd(s):
    """the driver's answer, percent-decoded to bytes"""
    out = bytearray()
    i = 0
    while i < len(s):
        if s[i] == "%" and len(s) >= i + 3:
            out.append(int(s[i + 1:i + 3], 16))
            i += 3
        else:
            out.append(ord(s[i]))
            i += 1
    return bytes(out)


def q_segs(q):
    """a query's segments as (whole key, raw value) pairs — '&' separates, no '=' means empty"""
    out = []
    for seg in q.split(b"&"):
        eq = seg.find(b"=")
        out.append((seg if eq < 0 else seg[:eq], b"" if eq < 0 else seg[eq + 1:]))
    return out


def ref_qraw(q, key, cap):
    if cap <= 0 or not key:
        return -1, None
    found = None
    for k, v in q_segs(q):
        if k != key:
            continue
        if found is not None:
            return -1, None                    # the key twice or more
        if len(v) + 1 > cap:
            return -1, None                    # the value does not fit cap - 1
        found = v
    return (0, None) if found is None else (1, found)


def ref_hex2(hi, lo):
    d = "0123456789abcdef"
    a, b = d.find(chr(hi).lower()), d.find(chr(lo).lower())
    return -1 if a < 0 or b < 0 else a * 16 + b


def ref_dec(raw, cap):
    """percent-decode exactly once; a bad escape or a decoded NUL is false; '+' is a literal"""
    if cap <= 0:
        return False, None
    out = bytearray()
    i = 0
    while i < len(raw):
        c = raw[i]
        if c == ord("%"):
            if i + 2 >= len(raw):
                return False, None                     # a short escape
            v = ref_hex2(raw[i + 1], raw[i + 2])
            if v < 0 or v == 0:
                return False, None                     # non-hex, or a NUL
            step = 3
        else:
            v, step = c, 1
        if len(out) + 1 >= cap:
            return False, None                         # the output does not fit cap (NUL in)
        out.append(v)
        i += step
    return True, bytes(out)


def ref_name_ok(n):
    if not n or n[0:1] == b".":
        return False
    if len(n) > NAME_MAX:
        return False
    for c in n:
        if c < 0x20 or c > 0x7E or c in BAD_CHARS:
            return False
    return n[-1:] not in (b" ", b".")


def ref_path_ok(n):
    """gal8-3: a display path — a name, or one folder name, '/', one name; 55 bytes whole."""
    if b"/" not in n:
        return ref_name_ok(n)
    if len(n) > NAME_MAX:
        return False
    album, _, leaf = n.partition(b"/")
    return ref_name_ok(album) and ref_name_ok(leaf)


MISSING, TWICE, BAD_ESCAPE, BAD_NAME = 1, 2, 3, 4


def ref_qname(q):
    found = None
    for k, v in q_segs(q):
        if k != b"name":
            continue
        if found is not None:
            return TWICE, None
        if len(v) > RAW_MAX:
            return BAD_NAME, None                      # past 3 * 55 raw bytes
        found = v
    if found is None:
        return MISSING, None
    ok, dec = ref_dec(found, 1 << 20)
    if not ok:
        return BAD_ESCAPE, None
    if not ref_path_ok(dec):
        return BAD_NAME, None
    return 0, dec


def ref_upload_ok(n):
    if not ref_path_ok(n):
        return False
    low = n.lower()
    if b".tmp" in low:
        return False
    return low.endswith(b".jpg") or low.endswith(b".jpeg")


def ref_qpart(q):
    vals = [v for k, v in q_segs(q) if k == b"part"]
    if len(vals) != 1 or len(vals[0]) > 3 * 7:
        return -1
    ok, v = ref_dec(vals[0], 1 << 20)
    if not ok:
        return -1
    return {b"orig": 0, b"preview": 1, b"crop": 2}.get(v, -1)


def ref_esc(s, cap):
    if cap <= 0:
        return 0, None
    out = bytearray()
    for c in s:
        if c in (0x22, 0x5C):
            t = b"\\" + bytes([c])
        elif c == 0x0A:
            t = b"\\n"
        elif c == 0x0D:
            t = b"\\r"
        elif c == 0x09:
            t = b"\\t"
        elif c < 0x20:
            t = ("\\u%04X" % c).encode()
        else:
            t = bytes([c])
        if len(out) + len(t) + 1 > cap:
            return 0, None
        out += t
    return len(out), bytes(out)


STATUS_WORDS = ["pending", "ready", "unsupported", "failed", "parked"]
REASON_WORDS = ["", "not_jpeg", "progressive", "unsupported_jpeg", "too_small", "read",
                "trunc", "write"]


def f32(x):
    """the float C stores, as the double C prints with %.9g"""
    return struct.unpack("f", struct.pack("f", x))[0]


def g9(f):
    return "%.9g" % f32(f)


def crop_json(cx, cy, zoom, rot):
    return '{"cx":%s,"cy":%s,"zoom":%s,"rot":%d}' % (g9(cx), g9(cy), g9(zoom), rot)


def bits(x):
    return struct.unpack("<I", struct.pack("<f", x))[0]


def ref_row(name, size, key, status, reason, fails_n, crop, first, cap):
    """the list's element, byte for byte; (0, None) for a cap that is too short"""
    _, esc = ref_esc(name, 1 << 20)
    cs = "null" if crop is None or crop[0] != size else crop_json(*crop[1:])
    s = '%s{"name":"%s","size":%d,"key":"%s","status":"%s","reason":"%s","fails":%d,"crop":%s}' % (
        "" if first else ",", esc.decode("latin-1"), size, key,
        STATUS_WORDS[status] if status < len(STATUS_WORDS) else "?",
        REASON_WORDS[reason] if reason < len(REASON_WORDS) else "?", fails_n, cs)
    b = s.encode("latin-1")
    if len(b) + 1 > cap:
        return 0, None
    return len(b), b



# ---------------------------------------------------------------------------------------
# The checks. Each one names the input, the answer and the design line it pins.
# ---------------------------------------------------------------------------------------
def ck_contract(d):
    """the shape of the file itself: §5's caps and enum values, and the contract's includes."""
    f = d.ask("api").split()
    check(f[1] == "256", "GAL_CROP_BODY_MAX is §5's 256")
    check(f[2] == "56", "ORB_GAL_NAME_MAX is §4's 56: a name to 55 bytes and its NUL")
    check(f[3] == str(16 * 1024 * 1024), "gal_part_cap(orig) is §5's 16 MiB")
    check(f[4] == str(512 * 1024), "gal_part_cap(preview) is §5's 512 KiB")
    check(f[5] == str(256 * 1024), "gal_part_cap(crop) is §5's 256 KiB")
    check(f[6] == "0", "gal_part_cap(GAL_PART_NONE) is 0")
    src = open(REQ_C).read()
    allowed = {"<stdbool.h>", "<stddef.h>", "<stdint.h>", "<string.h>", "<stdio.h>", "<math.h>",
               "<inttypes.h>", '"orb_json.h"', '"orb_photo_fmt.h"', '"orb_photo_req.h"'}
    got = set(re.findall(r'^\s*#\s*include\s*(<[^\n>]+>|"([^"]*)")', src, re.M))
    got = {g[0] if g[0].startswith("<") else '"' + g[1] + '"' for g in got}
    check(got <= allowed, "orb_photo_req.c includes only the contract's headers (got %s)" % sorted(got))
    check(not re.search(r"esp_|freertos|httpd", src),
          "orb_photo_req.c names no platform header, function or type (acceptance 3)")
    cmakelists = open(P("main", "CMakeLists.txt")).read()
    check('"gallery/orb_photo_req.c"' in cmakelists,
          "main/CMakeLists.txt builds gallery/orb_photo_req.c beside orb_photo_fmt.c")
    check('"gallery/orb_photo_fmt.c"' in cmakelists.split("gallery/orb_photo_req.c")[0],
          "and it sits beside orb_photo_fmt.c in SRCS, not elsewhere")
    hdr = open(REQ_H).read()
    for sig in ("int gal_q_raw(", "bool gal_pct_decode(", "gal_qerr_t gal_q_name(",
                "bool gal_upload_name_ok(", "gal_part_t gal_q_part(", "uint32_t gal_part_cap(",
                "gal_body_t gal_body_gate(", "bool gal_jpeg_head_ok(", "gal_cb_t gal_crop_body(",
                "size_t gal_json_esc(", "const char *gal_status_word(",
                "const char *gal_reason_word(", "size_t gal_list_row("):
        check(re.sub(r"\s+", " ", hdr).count(sig) == 1, "orb_photo_req.h declares %s" % sig)


def ck_qraw(d):
    """gal_q_raw: whole keys, the first value only, nothing decoded."""
    def go(q, key, cap, rc, val=None, why=""):
        EXTRA["line"] = "qraw %d %s %s" % (cap, pe(key), pe(q))
        r = d.ask(EXTRA["line"]).split(" ", 2)
        got = pd(r[2]) if r[2] != "-" else None
        check(int(r[1]) == rc and (val is None or got == val),
              "gal_q_raw(%s, %s, %d) -> %s%s" % (q.decode("latin-1"), key.decode(), cap,
                                                 rc, "" if val is None else " " + repr(val))
              + (" — " + why if why else ""))

    go(b"name=a&part=orig", b"name", 64, 1, b"a", "the pair the routes read first")
    go(b"name=a&part=orig", b"part", 64, 1, b"orig")
    go(b"xname=a", b"name", 64, 0, None, "keys match whole: xname is not name")
    go(b"name2=a", b"name", 64, 0, None, "keys match whole: name2 is not name")
    go(b"name", b"name", 64, 1, b"", "a key with no '=' is present and empty")
    go(b"name=", b"name", 64, 1, b"")
    go(b"name=a&name=b", b"name", 64, -1, None, "the key twice is no answer")
    go(b"name=a&x=1&name=b", b"name", 64, -1)
    go(b"name=" + b"b" * 300, b"name", 200, -1, None, "a value that will not fit cap - 1")
    go(b"name=" + b"b" * 199, b"name", 200, 1, b"b" * 199, "cap - 1 bytes is exactly the room")
    go(b"name=" + b"b" * 200, b"name", 200, -1, None, "and cap bytes is one too many")
    go(b"&&name=a&", b"name", 64, 1, b"a", "empty segments are skipped, not errors")
    go(b"a&name=a&", b"name", 64, 1, b"a")
    go(b"=a&name=a", b"name", 64, 1, b"a", "a keyless segment is not a match")
    go(b"part=orig", b"name", 64, 0, None, "another key is absence for this one")
    go(b"name=a%2Fb.jpg&part=orig", b"name", 64, 1, b"a%2Fb.jpg", "nothing is decoded here")
    go(b"name=a+b", b"name", 64, 1, b"a+b", "a plus is a plus, raw and later")
    go(b"name=&part=", b"part", 64, 1, b"")
    go(b"na%6De=a", b"name", 64, 0, None, "a key is not decoded: na%6De is not name")
    r = d.ask("qraw 0 name " + pe(b"name=a"))
    check(r.split(" ")[1] == "-1", "gal_q_raw with cap 0 is -1, and writes nothing")
    r = d.ask("qraw 8  name=a")
    check(r.split(" ")[1] == "-1", "gal_q_raw with an empty key is -1")

    rnd = random.Random(20261118)
    keys = [b"name", b"part", b"xname", b"name2", b"Name", b"nam", b""]
    vals = [b"", b"a", b"orig", b"a%2Fb.jpg", b"IMG%201.jpg", b"a+b", b"%", b"%zz", b"a%00b",
            b"100", b"crop", b"a=b", b"preview", b"x" * 55, b"%25"]
    for i in range(30):
        q = b"&".join(rnd.choice(keys) + (b"=" + rnd.choice(vals) if rnd.random() < 0.9 else b"")
                      for _ in range(rnd.randint(0, 5)))
        cap = rnd.choice([1, 2, 8, 16, 40, 200])
        k = rnd.choice(keys)
        wr, wv = ref_qraw(q, k, cap)
        EXTRA["line"] = "fuzz query " + repr(q)
        r = d.ask("qraw %d %s %s" % (cap, pe(k), pe(q))).split(" ", 2)
        got = pd(r[2]) if r[2] != "-" else None
        check(int(r[1]) == wr and (wr != 1 or got == wv),
              "gal_q_raw fuzz %r key %r cap %d -> %d" % (q, k, cap, wr))


def ck_decode(d):
    """gal_pct_decode: once, strict about escapes, silent about '/' and about '+'."""
    def go(raw, cap, ok, val=None, why=""):
        EXTRA["line"] = "dec %d %s" % (cap, pe(raw))
        r = d.ask(EXTRA["line"]).split(" ", 2)
        got = pd(r[2]) if r[2] != "-" else None
        check(int(r[1]) == (1 if ok else 0) and (val is None or got == val),
              "gal_pct_decode(%s, cap %d) -> %s%s%s" % (raw.decode("latin-1"), cap,
                                                      "true" if ok else "false",
                                                      "" if val is None else " " + repr(val),
                                                      " — " + why if why else ""))

    go(b"%20", 8, True, b" ")
    go(b"%2C", 8, True, b",")
    go(b"%2c", 8, True, b",", "a lowercase hex pair decodes")
    go(b"%28%29", 8, True, b"()")
    go(b"a%2Fb.jpg", 16, True, b"a/b.jpg", "a decoded '/' lands: the name rule refuses it")
    go(b"a%2fb.jpg", 16, True, b"a/b.jpg")
    go(b"%252F", 8, True, b"%2F", "decodes once: never '/'")
    go(b"a+b", 8, True, b"a+b", "a plus stays a plus")
    go(b"%zz", 8, False, None, "a non-hex escape is refused, not passed on")
    go(b"%4", 8, False, None, "a short escape is refused")
    go(b"%", 8, False, None, "a lone percent is refused")
    go(b"%g0", 8, False)
    go(b"%00", 8, False, None, "a decoded NUL is in no value")
    go(b"a%00b", 8, False)
    go(b"plain", 8, True, b"plain")
    go(b"", 8, True, b"")
    go(b"ab%2Cc", 5, True, b"ab,c", "four decoded bytes into cap 5")
    go(b"ab%2C", 4, True, b"ab,", "cap - 1 bytes of output fits exactly")
    go(b"ab%2Ccd", 4, False, None, "four decoded bytes do not fit cap 4")
    go(b"abcd", 5, True, b"abcd", "cap - 1 bytes of output exactly fills it")
    go(b"abcde", 5, False, None, "and one more does not")
    go(b"%2C%2C%2C", 3, False, None, "three decoded bytes need four bytes of room")
    go(b"%2C%2C", 3, True, b",,")
    go(b"%ff", 8, True, b"\xff", "a high byte decodes: the name rule below refuses it")
    go(b"%25", 8, True, b"%", "one percent sign survives the single pass")

    rnd = random.Random(467301)
    bits_ = [b"a", b"%20", b"%2C", b"%2f", b"%25", b" ", b"+", b"%41", b"%00", b"%zz", b"%",
             b"~", b"%7f", b"%c3%a9", b"1"]
    for i in range(30):
        raw = b"".join(rnd.choice(bits_) for _ in range(rnd.randint(1, 8)))
        cap = rnd.randint(1, 12)
        wok, wval = ref_dec(raw, cap)
        EXTRA["line"] = "dec fuzz %r cap %d" % (raw, cap)
        r = d.ask("dec %d %s" % (cap, pe(raw))).split(" ", 2)
        got = pd(r[2]) if r[2] != "-" else None
        check(int(r[1]) == (1 if wok else 0) and (not wok or got == wval),
              "gal_pct_decode fuzz %r cap %d -> %s" % (raw, cap, wok))



def ck_name(d):
    """gal_q_name over design §8's name rows: decode once, then the name rule judges."""
    def go(q, code, name=None, why=""):
        EXTRA["line"] = "name " + pe(q)
        r = d.ask(EXTRA["line"]).split(" ")
        got = pd(r[2]) if r[2] != "-" else None
        ok = int(r[1]) == code and (name is None or got == name.encode())
        if code:                                     # §5: out is written only on GAL_Q_OK
            ok = ok and r[3] == "0"
        check(ok, "gal_q_name(%s) -> %s%s%s" % (q.decode("latin-1"), code,
                                                "" if name is None else " " + repr(name),
                                                " — " + why if why else ""))

    N55 = "a" * 55
    go(b"name=a.jpg", 0, "a.jpg")
    go(b"name=a%2Fb.jpg", 0, "a/b.jpg", "gal8-3: one folder deep is a folder photo's display path")
    go(b"name=a%2fb.jpg", 0, "a/b.jpg", "either case of the escape")
    go(b"name=a%2Fb%2Fc.jpg", BAD_NAME, None, "two folders deep is past one level")
    go(b"name=..%2Fx.jpg", BAD_NAME, None, "a dot-dot folder is the traversal itself")
    go(b"name=%2Fx.jpg", BAD_NAME, None, "an empty folder half: the absolute path")
    go(b"name=a%2F", BAD_NAME, None, "an empty file half")
    go(b"name=a%2F..", BAD_NAME, None, "a dot-dot file half")
    go(b"name=.a%2Fx.jpg", BAD_NAME, None, "a hidden folder")
    go(b"name=a%5C..%2Fx.jpg", BAD_NAME, None, "a backslash in the folder half")
    go(b"name=" + ("a" * 30 + "%2F" + "b" * 25).encode(), BAD_NAME, None,
       "a path of 56 bytes is past the record, however its halves stand")
    go(b"name=" + ("a" * 30 + "%2F" + "b" * 24).encode(), 0, "a" * 30 + "/" + "b" * 24,
       "and 55 fits")
    go(b"name=..%2F..%2Fx.jpg", BAD_NAME, None, "the classic double-dot path")
    go(b"name=%2e%2e", BAD_NAME, None, 'a decoded ".." is not a name')
    go(b"name=.", BAD_NAME, None, "a lone dot is not a name")
    go(b"name=.hidden.jpg", BAD_NAME, None, "a leading dot is hidden, not a photo")
    go(b"name=IMG%201%20(1).jpg", 0, "IMG 1 (1).jpg", "spaces and parens, ruling 20's shape")
    go(b"name=IMG_1234%20%281%29.jpg", 0, "IMG_1234 (1).jpg")
    go(b"name=a%2Cb.jpg", 0, "a,b.jpg", "the byte the v1 fake decoded and the device did not")
    go(b"name=a%252Fb.jpg", 0, "a%2Fb.jpg", "decoded once: %2F survives as three bytes")
    go(b"name=" + N55.encode(), 0, N55, "55 bytes is the cap and fits")
    go(b"name=" + (N55 + "b").encode(), BAD_NAME, None, "56 bytes is one over")
    go(b"name=a.jpg%20", BAD_NAME, None, "a trailing space: FatFs snips it on lookup")
    go(b"name=a.jpg.", BAD_NAME, None, "a trailing dot, likewise")
    go(b"name=a.jpg%2e", BAD_NAME, None, "and a decoded one too")
    go(b"name=", BAD_NAME, None, "present and empty is not a name")
    go(b"name", BAD_NAME, None, "no '=' is a present empty value, then the same refusal")
    go(b"part=orig", MISSING, None, "no name at all")
    go(b"", MISSING, None, "an empty query has no name")
    go(b"name=a&name=b", TWICE, None, "twice is a decision the handler cannot make for itself")
    go(b"name=a&x=1&name=b", TWICE)
    go(b"name=a%zzb.jpg", BAD_ESCAPE, None, "a bad escape is refused, not passed on")
    go(b"name=a%4", BAD_ESCAPE, None, "a short escape")
    go(b"name=a%", BAD_ESCAPE, None, "a lone percent")
    go(b"name=a%00b", BAD_ESCAPE, None, "a decoded NUL")
    go(b"name=" + b"a" * 166, BAD_NAME, None, "166 raw bytes is past 3 * 55")
    go(b"name=" + b"a" * 165, BAD_NAME, None, "165 raw bytes of 'a' decodes to 165 bytes: too long")
    go(b"name=a%C3%A9b.jpg", BAD_NAME, None, "a high byte is CP437, not a photo name")
    go(b"name=a%22b.jpg", BAD_NAME, None, "a quote would break the JSON the list emits")
    go(b"name=a%5Cb.jpg", BAD_NAME, None, "a backslash likewise")
    go(b"name=a%3Ab.jpg", BAD_NAME, None, "FAT's own list: a colon")
    go(b"name=a%7Cb.jpg", BAD_NAME, None, "and a pipe")
    go(b"name=+", 0, "+", "a lone plus is a legal, literal name")
    go(b"name=%2B", 0, "+", "escaped or not it stays a plus: nothing turns it into a space")
    go(b"name=a+b", 0, "a+b", "and in the middle too")
    go(b"name=a.jpg&xname=b.jpg", 0, "a.jpg", "a neighbour key never steals the value")
    go(b"name2=a.jpg", MISSING, None, "and a key that starts the same way is absent")
    go(b"xname=a.jpg", MISSING)
    go(b"name=a.jpg&part=crop", 0, "a.jpg", "the other parameter is not the name's business")
    go(b"Name=a.jpg&name=b.jpg", 0, "b.jpg", "a query key is case-sensitive")

    rnd = random.Random(90210)
    for i in range(28):
        raw = b"".join(rnd.choice([b"a", b"%20", b"%2C", b"%2e", b"%2F", b"%25", b".jpg", b" ", b"+",
                                   b"%22", b"%00", b"%zz", b"%ff", b"_", b"(", b"%29", b"-", b".",
                                   b"a" * 12, b"%"])
                       for _ in range(rnd.randint(1, 9)))
        q = b"name=" + raw
        code, nm = ref_qname(q)
        EXTRA["line"] = "name fuzz %r" % q
        r = d.ask("name " + pe(q)).split(" ")
        got = pd(r[2]) if r[2] != "-" else None
        check(int(r[1]) == code and (code != 0 or got == nm),
              "gal_q_name fuzz %r -> %d" % (q, code))


def ck_upload(d):
    """gal_upload_name_ok: the name rule, plus .jpg/.jpeg, plus no .tmp anywhere (§1, §7)."""
    rnd = random.Random(31337)

    def go(n, want, why=""):
        b = n.encode() if isinstance(n, str) else n
        r = d.ask("uname " + pe(b))
        check(r.split(" ")[1] == ("1" if want else "0"),
              "gal_upload_name_ok(%r) -> %s%s" % (n, want, " — " + why if why else ""))

    go("a.jpg", True)
    go("A.JPEG", True, "either extension, either case")
    go("IMG 1 (1).Jpg", True, "the camera's own name, mixed case")
    go("PXL_20261117_142233123.PORTRAIT.jpg", True, "a Pixel's 35-byte name (design §1)")
    go("a.JPG", True)
    go("a.JpEg", True)
    go("a.png", False, "the page only ever makes JPEGs (the design's Q4 pick)")
    go("a.jpg.part", False, "a .part tail is not the extension: no .jpg at the end")
    go("a.tmp.jpg", False, "the worker's walk skips any name containing .tmp (§1)")
    go("a.TMP.jpg", False, "and that check is case-insensitive")
    go("a.tmp", False)
    go("a.tmpx.jpg", False, ".tmp anywhere, not only as an extension")
    go(".jpg", False, "a leading dot is hidden before it is ever an extension")
    go("jpg", False, "an extension is not a name")
    go("a.jpg ", False, "the name rule's trailing space")
    go("a" * 50 + ".jpeg", True, "exactly 55 bytes")
    go("a" * 51 + ".jpeg", False, "56 is past the name rule")
    go("a.jpgx", False)
    go("a;b.jpg", True, "a semicolon is printable and FAT allows it: the walk still shows it")
    go("Timi/a.jpg", True, "gal8: an album's photo, filed straight into the album")
    go("Timi/a.png", False, "the extension rule holds for the album's photo too")
    go("a.tmp/b.jpg", False, "a .tmp album half is refused like a .tmp name")
    go("../a.jpg", False, "no climbing out of Photos/")
    go("/a.jpg", False, "no empty album half")
    go("a//b.jpg", False, "no doubled slash")
    go("a/b/c.jpg", False, "one level of albums, never two")
    go("Timi/", False, "an album is not a photo")
    go("a" * 20 + "/" + "b" * 30 + ".jpg", True, "a 55-byte album path")
    go("a" * 21 + "/" + "b" * 30 + ".jpg", False, "56 bytes is past index.bin's field")
    for i in range(12):
        n = "x" * rnd.randint(0, 60) + rnd.choice([".jpg", ".jpeg", ".tmp.jpg", ".txt", ""])
        want = ref_upload_ok(n.encode())
        check(d.ask("uname " + pe(n)).split(" ")[1] == ("1" if want else "0"),
              "gal_upload_name_ok fuzz %r -> %s" % (n, want))



def ck_part(d):
    """gal_q_part: whole word, once, decoded before it is compared (ruling 20)."""
    rnd = random.Random(2024)

    def go(q, want, why=""):
        EXTRA["line"] = "part " + pe(q)
        r = d.ask(EXTRA["line"])
        check(int(r.split(" ")[1]) == want,
              "gal_q_part(%s) -> %d%s" % (q.decode("latin-1"), want, " — " + why if why else ""))

    go(b"part=orig", 0)
    go(b"part=preview", 1)
    go(b"part=crop", 2)
    go(b"part=%6Frig", 0, "decoded once, then compared: %6F is an 'o'")
    go(b"part=%63rop", 2)
    go(b"name=a&part=crop", 2, "another key does not hide it")
    go(b"", -1, "absent")
    go(b"part=", -1, "present and empty is not a part")
    go(b"part", -1, "no '=' is the same empty value")
    go(b"part=orig&part=crop", -1, "twice is no answer")
    go(b"part=ORIG", -1, "case-sensitive: an uppercase ORIG is not the orig part")
    go(b"part=orig%00", -1, "a decoded NUL is a bad escape, and so no part")
    go(b"part=origx", -1, "a prefix of a part is not a part")
    go(b"part=orig%20", -1, "nor is one with a trailing space")
    go(b"part=xorig", -1)
    go(b"part=PreView", -1)
    go(b"parts=orig", -1, "whole key: parts is not part")
    go(b"part=" + b"o" * 22, -1, "a value past the part's own room is no part")
    for i in range(14):
        q = b"&".join(rnd.choice([b"part=" + v for v in
                                  [b"orig", b"crop", b"preview", b"", b"%6Fr%69g", b"ORIG", b"x"]] +
                                 [b"name=a", b"part=cr%6Fp"])
                      for _ in range(rnd.randint(1, 3)))
        want = ref_qpart(q)
        check(int(d.ask("part " + pe(q)).split(" ")[1]) == want,
              "gal_q_part fuzz %r -> %d" % (q, want))


def ck_gate(d):
    """gal_body_gate: the header first, then the length, then the cap (§7's step 2)."""
    def go(n, te, cap, want, why=""):
        r = d.ask("gate %d %d %d" % (n, 1 if te else 0, cap))
        check(int(r.split(" ")[1]) == want,
              "gal_body_gate(%d, te=%d, %d) -> %d%s" % (n, te, cap, want,
                                                        " — " + why if why else ""))

    go(0, False, 256, 2, "no Content-Length is no body to read: 411")
    go(10, True, 256, 1, "chunked beside a Content-Length is still chunked")
    go(0, True, 256, 1, "chunked with none at all")
    go(257, False, 256, 3, "one byte over the cap")
    go(256, False, 256, 0, "exactly the cap is inside it")
    go(1, False, 256, 0)
    go(16 * 1024 * 1024, False, 16 * 1024 * 1024, 0, "an orig at its cap")
    go(16 * 1024 * 1024 + 1, False, 16 * 1024 * 1024, 3)
    go(1024, False, 512 * 1024, 0)
    go(4294967296, False, 512 * 1024, 3, "a size_t body length over a 32-bit cap")
    go(5, True, 4294967296, 1, "Transfer-Encoding answers before the cap is even looked at")


def ck_jhead(d):
    """gal_jpeg_head_ok: three bytes, because that is all a head can promise."""
    def go(h, want, why=""):
        r = d.ask("jhead " + h)
        check(r.split(" ")[1] == ("1" if want else "0"),
              "gal_jpeg_head_ok(%s) -> %s%s" % (h, want, " — " + why if why else ""))

    go("ffd8ffe0", True, "the JFIF head")
    go("ffd8ffdb", True, "an SOF0 straight after SOI")
    go("ffd8", False, "two bytes is not three: §7 reads exactly the first three")
    go("ffd800", False, "a third byte that is not FF is not a JPEG")
    go("89504e47", False, "a PNG refuses here, before anything is written")
    go("", False, "nothing at all")
    go("ff", False)
    go("d8ff", False, "SOI in the wrong order")
    go("ffd8ff", True)
    go("ffd9ffd8", False, "EOI first")


def ck_nulls(d):
    """every entry point with a NULL argument: the answer §5 promises, and nothing written."""
    f = d.ask("nulls").split()
    want = ["-1", "-1", "-1", "0", "0", "1", "0", "-1", "0", "2", "2", "0", "0"]
    for i, w in enumerate(want):
        check(f[1 + i] == w, "NULL arg %d answers %s (got %s)" % (i, w, f[1 + i]))
    check(f[14] == "1", "the NULL paths wrote nothing to the caller's buffer")
    check(f[15] == "1", 'and a refusal sets *field to "", §5\'s "" when none')



def ck_crop(d):
    """gal_crop_body: every row of design §5's grammar and §8's crop row."""
    def go(body, code, field="", exp=None, why=""):
        """exp: (size, cx, cy, zoom, rot, auto) on OK/AUTO; nothing is written on a refusal."""
        EXTRA["line"] = "crop " + repr(body)[:200]
        f = d.ask("crop " + pe(body)).split(" ")
        got_field = pd(f[2]) if f[2] != "-" else b""
        ok = int(f[1]) == code and got_field == field.encode()
        if exp is None:                              # §5: out belongs to the caller on a refusal
            ok = ok and f[9] == "0" and f[8] == "-1"
        else:                                        # and the whole struct on an acceptance
            ok = (ok and f[9] == "1"
                  and f[3] == str(exp[0]) and f[7] == str(exp[4]) and f[8] == str(exp[5])
                  and f[4] == "%08x" % bits(exp[1]) and f[5] == "%08x" % bits(exp[2])
                  and f[6] == "%08x" % bits(exp[3]))
        check(ok, "gal_crop_body(%s) -> %d %r%s%s" % (
            body.decode("latin-1")[:90], code, field,
            "" if exp is None else " " + str(exp), " — " + why if why else ""))

    go(b'{"size":4183552,"cx":0.62,"cy":0.41,"zoom":2.3,"rot":0}', 0, "",
       (4183552, 0.62, 0.41, 2.3, 0, 0), "the canonical body §6's route is given")
    go(b'{"size":100,"auto":true}', 1, "", (100, 0, 0, 0, 0, 1), "the AUTO body")
    go(b'{"auto":true,"size":100}', 1, "", (100, 0, 0, 0, 0, 1), "the two members, other way round")
    go(b'{"size":1,"auto":true,"cx":0.5}', 4, "auto", None, "auto beside a number is an unknown member")
    go(b'{"size":1,"auto":true,"rot":0}', 4, "auto")
    go(b'{"size":1,"cx":0.5,"cy":0.5,"zoom":1,"rot":0,"auto":true}', 4, "auto",
       None, "all five plus auto")
    go(b'{"auto":true}', 6, "size", None, "an auto body with no size is a body short of size")
    go(b'{"auto":true,"x":1}', 4, "x", None, "a member the grammar does not know, seen first")
    go(b'{"size":1e999,"cx":0.5,"cy":0.5,"zoom":1,"rot":0}', 7, "size", None,
       "1e999 is an infinity, and no size")
    go(b'{"size":1,"cx":1e999,"cy":0.5,"zoom":1,"rot":0}', 7, "cx", None, "no fraction is infinite")
    go(b'{"size":1,"cx":0.5,"cy":0.5,"zoom":1e308,"rot":0}', 7, "zoom", None, "nor is 1e308")
    go(b'{"size":1,"cx":-1,"cy":0.5,"zoom":1,"rot":0}', 7, "cx", None, "below the square")
    go(b'{"size":1,"cx":1.5,"cy":0.5,"zoom":1,"rot":0}', 7, "cx", None, "or above it")
    go(b'{"size":1,"cx":0.5,"cy":0.5,"zoom":1,"rot":0}NaN', 2, "", None, "NaN is no value")
    go(b'{"size":1,"cx":NaN,"cy":0.5,"zoom":1,"rot":0}', 2, "", None,
       "orb_json starts a number at - or a digit: a JSON error, not a number")
    go(b'{"size":1,"cx":"0.5","cy":0.5,"zoom":1,"rot":0}', 7, "cx", None, "a string is not a number")
    go(b'{"size":1,"cx":null,"cy":0.5,"zoom":1,"rot":0}', 7, "cx", None, "nor is null")
    go(b'{"size":1,"cx":true,"cy":0.5,"zoom":1,"rot":0}', 7, "cx", None, "nor is true")
    go(b'{"size":1,"cx":{"a":1},"cy":0.5,"zoom":1,"rot":0}', 7, "cx", None,
       "a nested object is skipped whole and then refused")
    go(b'{"size":[1],"cx":0.5,"cy":0.5,"zoom":1,"rot":0}', 7, "size", None, "nor a nested array")
    go(b'{"size":1,"auto":false}', 7, "auto", None, "auto:false is not the auto body")
    go(b'{"size":1,"cx":0.5,"cy":0.5,"zoom":1}', 6, "rot", None, "a body short of rot")
    go(b'{"size":1,"cx":0.5,"cy":0.5}', 6, "zoom", None, "short of zoom, named by the order")
    go(b'{"size":1,"cx":0.5}', 6, "cy")
    go(b'{"size":1}', 6, "cx", None, "and the first missing after size is cx")
    go(b'{"cx":0.5,"cy":0.5,"zoom":1,"rot":0}', 6, "size", None, "size leads the order")
    go(b'{}', 6, "size", None, "an empty object is short of all five")
    go(b'{"size":1,"x":2,"cx":0.5,"cy":0.5,"zoom":1,"rot":0}', 4, "x", None, "an extra member")
    go(b'{"size":1,"size":1,"cx":0.5,"cy":0.5,"zoom":1,"rot":0}', 5, "size", None, "twice")
    go(b'{"size":1,"cx":0.5,"cy":0.5,"zoom":1,"rot":0,"rot":0}', 5, "rot")
    go(b'{"size":1,"cx":0.5,"cy":0.5,"cy":0.5,"zoom":1,"rot":0}', 5, "cy")
    go(b'{"auto":true,"auto":true}', 5, "auto", None, "the duplicate check runs as it comes")
    go(b'[1]', 3, "", None, "an array is not an object")
    go(b'[{"size":1}]', 3, "")
    go(b'"x"', 2, "", None, "a bare string is not an object")
    go(b'null', 2, "")
    go(b'123', 2, "")



FULL_FILL = [1, 0.5, 0.5, 1.0, 0]        # the five numbers a filled-out body stands on


CB_FIELDS = ["size", "cx", "cy", "zoom", "rot"]      # design §5: MISSING names the first short
KNOWN = CB_FIELDS + ["auto"]                         # members this grammar knows, case-sensitive


def ck_cropfuzz(d):
    """gal_crop_body over bodies built from fragments, so every answer is known by construction."""
    # (key, text, kind, value): kind ok = a member this grammar allows, bad = a value it does
    # not, unk = a member the grammar does not know; CUT is a key orb_json must truncate.
    F = [
        ('size', '1', "ok", 1), ('size', '4294967295', "ok", 4294967295),
        ('size', '1e2', "ok", 100), ('size', '0', "bad", 0), ('size', '1.5', "bad", 0),
        ('size', '4294967296', "bad", 0), ('size', '"1"', "bad", 0), ('size', 'null', "bad", 0),
        ('size', '{}', "bad", 0), ('size', '[1,2]', "bad", 0), ('size', '1e999', "bad", 0),
        ('cx', '0', "ok", 0.0), ('cx', '1', "ok", 1.0), ('cx', '0.5', "ok", 0.5),
        ('cx', '-0.01', "bad", 0), ('cx', '1.0001', "bad", 0), ('cx', '1e999', "bad", 0),
        ('cx', '"0.5"', "bad", 0), ('cx', '[]', "bad", 0), ('cx', 'true', "bad", 0),
        ('cy', '0', "ok", 0.0), ('cy', '0.25', "ok", 0.25), ('cy', '1', "ok", 1.0),
        ('cy', '-0.5', "bad", 0), ('cy', '1e308', "bad", 0), ('cy', 'null', "bad", 0),
        ('zoom', '1', "ok", 1.0), ('zoom', '16', "ok", 16.0), ('zoom', '1.0', "ok", 1.0),
        ('zoom', '16.0001', "bad", 0), ('zoom', '0.9999', "bad", 0), ('zoom', '1e-3', "bad", 0),
        ('zoom', '"2"', "bad", 0),
        ('rot', '0', "ok", 0), ('rot', '3', "ok", 3), ('rot', '1', "ok", 1), ('rot', '2e0', "ok", 2),
        ('rot', '1.5', "bad", 0), ('rot', '4', "bad", 0), ('rot', '-1', "bad", 0),
        ('rot', 'null', "bad", 0),
        ('x', '1', "unk", 0), ('Size', '1', "unk", 0), ('size2', '1', "unk", 0),
        ('zoom2', '1', "unk", 0), ('AUTo', 'true', "unk", 0), ('', '1', "unk", 0),
    ]
    CUT = ("q" * 40, "q" * 31)
    rnd = random.Random(1717)

    def expect(frags, junk):
        """design §5's order, over the fragments this body was built from"""
        seen = {}
        for key, kind, val in frags:
            if kind == "cut":
                return 4, CUT[1], None
            if key not in KNOWN:
                return 4, key, None
            if key in seen:
                return 5, key, None
            if kind == "bad":
                return 7, key, None
            seen[key] = val
        if junk:                                      # the tail is part of the body's shape
            return 2, "", None
        if "auto" in seen:
            if any(x in seen for x in ("cx", "cy", "zoom", "rot")):
                return 4, "auto", None
            if "size" not in seen:
                return 6, "size", None
            return 1, "", (seen["size"], 0, 0, 0, 0, 1)
        for k in CB_FIELDS:
            if k not in seen:
                return 6, k, None
        return 0, "", (seen["size"], seen["cx"], seen["cy"], seen["zoom"], seen["rot"], 0)

    def ask(body, code, field, exp, why):
        EXTRA["line"] = "crop fuzz " + repr(body)[:200]
        f = d.ask("crop " + pe(body)).split(" ")
        got_field = pd(f[2]) if f[2] != "-" else b""
        ok = int(f[1]) == code and got_field == field.encode()
        if exp is None:
            ok = ok and f[9] == "0"
        else:
            ok = (ok and f[9] == "1" and f[3] == str(exp[0]) and f[7] == str(exp[4])
                  and f[8] == str(exp[5])
                  and f[4] == "%08x" % bits(exp[1]) and f[5] == "%08x" % bits(exp[2])
                  and f[6] == "%08x" % bits(exp[3]))
        check(ok, "%s: %s -> %d %r" % (why, body.decode("latin-1")[:130], code, field))

    def build(frags, junk):
        text = [b'"%s":%s' % (CUT[0].encode() if kind == "cut" else key.encode(),
                              b"1" if kind == "cut" else raw.encode())
                for key, kind, val, raw in frags]
        return b"{" + b",".join(text) + b"}" + (b" x" if junk else b"")

    for i in range(26):
        frags = []
        for _ in range(rnd.randint(1, 5)):
            if rnd.random() < 0.08:
                frags.append((CUT[0], "cut", None, ""))
                break
            k, raw, kind, val = rnd.choice(F)
            frags.append((k, kind, val, raw))
        junk = rnd.random() < 0.15
        code, field, exp = expect([(k, kd, vv) for k, kd, vv, _ in frags], junk)
        ask(build(frags, junk), code, field, exp, "crop fuzz %d" % i)
        if i % 4 == 0:                               # the same members, filled out to a whole body
            have = {k for k, _, _, _ in frags}
            fill = [(k, "ok", FULL_FILL[j], raw) for j, (k, raw) in
                    enumerate([("size", "1"), ("cx", "0.5"), ("cy", "0.5"), ("zoom", "1"),
                               ("rot", "0")]) if k not in have and k not in ("auto",)]
            frags2 = [f for f in frags if f[1] != "cut"] + fill
            c2, f2, e2 = expect([(k, kd, vv) for k, kd, vv, _ in frags2], False)
            ask(build(frags2, False), c2, f2, e2, "crop fuzz %d filled" % i)
    ask(b'{"size":1,"cx":0.5,"cy":0.5,"zoom":1,"rot":0}', 0, "", (1, 0.5, 0.5, 1, 0, 0),
        "the body the editor sends")
    ask(b'{"' + CUT[0].encode() + b'":1}', 4, CUT[1], None, "a 40-byte key is cut at 31: unknown")
    ask(b'{"size":1,"cx":0.5,"cy":0.5,"zoom":1,"rot":0} x', 2, "", None, "a space and a letter")
    ask(b'{"size":1,"x":2} x', 4, "x", None, "the member it tripped on is the answer, §5's order")
    ask(b'\n{"size":42,"auto":true}\n', 1, "", (42, 0, 0, 0, 0, 1), "the auto body, newline-wrapped")
    ask(b'[{"size":1,"auto":true}]', 3, "", None, "the same members inside an array")



def ck_abody(d):
    """gal8-3: gal_album_body — crop's grammar over three string members, each route's set."""
    NAME, FROM, TO = 1, 2, 4
    OK, BAD_JSON, NOT_OBJECT, UNKNOWN, DUPLICATE, BAD_VALUE, MISSING = range(7)

    def go(want, body, rc, vals=None, why=""):
        if isinstance(body, str):
            body = body.encode()
        EXTRA["line"] = "abody %d %s" % (want, pe(body))
        r = d.ask(EXTRA["line"]).split(" ")
        got = [None if x == "-" else pd(x) for x in r[3:6]]
        ok = r[0] == "abody" and int(r[1]) == rc and "!" not in r[3:6]
        if vals is not None:
            ok = ok and got == [None if v is None else v.encode() for v in vals]
        check(ok, "gal_album_body(%d, %r) -> %d %s%s" % (want, body[:60], rc, vals or "",
                                                         " — " + why if why else ""))

    go(NAME, '{"name":"Trips"}', OK, ["Trips", None, None], "album-create's one member")
    go(FROM | TO, '{"from":"A","to":"B"}', OK, [None, "A", "B"], "album-rename's pair")
    go(FROM | TO, ' {"to":"B" , "from":"A"}\r\n', OK, [None, "A", "B"], "any order, whitespace around")
    go(NAME | FROM | TO, '{"name":"p.jpg","from":"","to":"T"}', OK, ["p.jpg", None, "T"],
       "an empty string is a value: the root album")
    go(NAME, '{"name":"T","to":"x"}', UNKNOWN, None, "a member the route does not take")
    go(NAME, '{"Name":"T"}', UNKNOWN, None, "keys are case-sensitive")
    go(NAME, '{"name":"T","name":"U"}', DUPLICATE, None, "a second spelling of one member")
    go(NAME | FROM | TO, '{"name":"p","from":""}', MISSING, None, "every member must stand")
    go(NAME, '{}', MISSING, None, "an empty object")
    go(NAME, '{"name":1}', BAD_VALUE, None, "a number")
    go(NAME, '{"name":null}', BAD_VALUE, None, "a null")
    go(NAME, '{"name":true}', BAD_VALUE, None, "a bool")
    go(NAME, '{"name":["T"]}', BAD_VALUE, None, "an array")
    go(NAME, '{"name":{"a":"b"}}', BAD_VALUE, None, "an object")
    go(NAME, '["T"]', NOT_OBJECT, None, "the root is an array")
    go(NAME, '"T"', BAD_JSON, None, "the root is a string")
    go(NAME, '{"name":"T"', BAD_JSON, None, "no close")
    go(NAME, '{"name":"T"}}', BAD_JSON, None, "a second close")
    go(NAME, '{"name":"T"} {}', BAD_JSON, None, "a second object after it")
    go(NAME, b'{"name":"T"}\x00', BAD_JSON, None, "a NUL after it")
    go(NAME, '', BAD_JSON, None, "nothing at all")
    go(NAME, '{"name":"%s"}' % ("a" * 55), OK, ["a" * 55, None, None], "55 bytes lands whole")
    go(NAME, '{"name":"%s"}' % ("a" * 56), OK, ["/", None, None],
       "56 bytes lands as the name no rule passes, never cut to 55")
    go(NAME, '{"name":"%s"}' % ("a" * 200), OK, ["/", None, None],
       "and so does a string the tokenizer cut")
    go(NAME, r'{"name":"a\/b"}', OK, ["a/b", None, None],
       "escapes are the tokenizer's, decoded once (the route's name rule judges the slash)")


def ck_esc(d):
    """gal_json_esc: the escape the list's rows lean on (§5, §6)."""
    def go(s, cap, want=None, why=""):
        EXTRA["line"] = "esc %d %s" % (cap, pe(s))
        r = d.ask(EXTRA["line"]).split(" ", 2)
        got = pd(r[2]) if r[2] != "-" else b""
        wlen, wexp = ref_esc(s, cap)
        check(int(r[1]) == wlen and (wlen == 0 or got == wexp) and (want is None or got == want),
              "gal_json_esc(%s, cap %d) -> %d %r%s" % (s.decode("latin-1"), cap, wlen,
                                                       wexp, " — " + why if why else ""))

    go(b'a"b\\c', 64, b'a\\"b\\\\c', "the two characters JSON quotes")
    go(b"\n", 64, b"\\n", "a newline becomes its escape")
    go(b"\r", 64, b"\\r")
    go(b"\t", 64, b"\\t")
    go(b"\x01", 64, b"\\u0001", "any other control byte becomes \\u00XX")
    go(b"\x1f", 64, b"\\u001F")
    go(b"", 64, b"", 'the empty string answers 0 and writes ""')
    go(b"a", 2, b"a", "one byte into cap 2 is exactly enough")
    go(b"a", 1, None, "and cap 1 is not")
    go(b'ab"cd', 5, None, "a cap that would cut an escape refuses the whole thing: 0")
    go(b'ab"cd', 7, b'ab\\"cd', "and the room for it is seven: six bytes and the NUL")
    go(b'ab"cd', 6, None, "six is one short, and a refusal writes nothing")
    go(b"\xe9", 64, b"\xe9", "a high byte is copied as it stands: the name rule refused it upstream")
    go(b"plain.jpg", 64, b"plain.jpg")
    rnd2 = random.Random(555)
    for i in range(14):
        s = bytes(rnd2.choice([0x41, 0x22, 0x5C, 0x0A, 0x09, 0x01, 0x7F, 0xC3, 0x2E, 0x20, 0x0D])
                  for _ in range(rnd2.randint(0, 7)))
        cap = rnd2.randint(1, 40)
        wlen, wexp = ref_esc(s, cap)
        r = d.ask("esc %d %s" % (cap, pe(s))).split(" ", 2)
        check(int(r[1]) == wlen and (wlen == 0 or pd(r[2]) == wexp),
              "gal_json_esc fuzz %r cap %d -> %d" % (s, cap, wlen))


def ck_words(d):
    """the list's words for index.bin's two columns, and the ? past the enum."""
    def word(kind, v):
        f = d.ask("word %s %d" % (kind, v)).split(" ", 3)
        return b"" if f[3] == "-" else pd(f[3])

    for i, w in enumerate(STATUS_WORDS):
        check(word("s", i) == w.encode(), "gal_status_word(%d) is %r" % (i, w))
    for i, w in enumerate(REASON_WORDS):
        check(word("r", i) == w.encode(), "gal_reason_word(%d) is %r" % (i, w))
    check(word("s", 99) == b"?", 'a status past the enum answers "?"')
    check(word("r", 99) == b"?", "and a reason past it")
    check(word("s", 5) == b"?", "one past parked is not a word")
    check(word("r", 200) == b"?", "nor is 200 a reason (a corrupt index)")
    check(word("r", 0) == b"", 'reason 0 is the empty string, not "none"')
    check(word("s", 0) == b"pending", "and the enum's own order, not alphabetical")


def ck_row(d):
    """gal_list_row: design §6's row, byte for byte, and the crop joined only at its own size."""
    K = "0123abcd ef".replace(" ", "")

    def go(name, size, key, status, reason, fails_n, crop, first, cap=None, why=""):
        c = 4096 if cap is None else cap
        cs = "-" if crop is None else "%d,%08x,%08x,%08x,%d" % (
            crop[0], bits(crop[1]), bits(crop[2]), bits(crop[3]), crop[4])
        EXTRA["line"] = "row %d %d %s %d %s %d %d %d %s" % (
            1 if first else 0, c, pe(name), size, key, status, reason, fails_n, cs)
        r = d.ask(EXTRA["line"]).split(" ", 2)
        got = pd(r[2]) if r[2] != "-" else b""
        wlen, wexp = ref_row(name, size, key, status, reason, fails_n, crop, first, c)
        check(int(r[1]) == wlen and (wlen == 0 or got == wexp),
              "gal_list_row(%r, size %d, crop %s, first=%s, cap %s) -> %d %r%s" % (
                  name, size, crop, first, cap, wlen, wexp if wlen else b"",
                  " — " + why if why else ""))
        return wlen

    ROW = (b"a.jpg", 4183552, K, 1, 0, 0)
    EXACT = ('{"name":"a.jpg","size":4183552,"key":"0123abcdef","status":"ready",'
             '"reason":"","fails":0,"crop":null}')
    n = go(*ROW, None, True, why="the first row, no crop")
    check(pd(d.ask("row 1 4096 " + pe(b"a.jpg") + " 4183552 " + K + " 1 0 0 -").split(" ", 2)[2])
          == EXACT.encode(), "the first row, spelled out byte for byte (§6, no spaces)")
    check(n == len(EXACT), "and its length is that shape's %d bytes" % len(EXACT))
    check(pd(d.ask("row 0 4096 " + pe(b"a.jpg") + " 4183552 " + K + " 1 0 0 -").split(" ", 2)[2])
          == ("," + EXACT).encode(), "and the second row is the same with a leading comma")
    go(*ROW, (4183552, 0.62, 0.41, 2.3, 0), True, why="§6's crop at the row's own size")
    go(*ROW, (4183551, 0.62, 0.41, 2.3, 0), True,
       why="a crop for another size is no crop: the identity check (§2.5)")
    go(b"a.jpg", 7, K, 0, 1, 3, None, True, why="a pending row that is not a JPEG, three failures")
    go(b"a.jpg", 7, K, 2, 2, 0, None, True, why="unsupported, progressive")
    go(b"a.jpg", 7, K, 3, 6, 255, None, True, why="failed on a trunc, at the fail cap")
    go(b"a.jpg", 7, K, 4, 7, 1, None, False, why="parked, write")
    go(b"a.jpg", 0, K, 5, 9, 0, None, True, why="a status or reason past the enum prints ?")
    go(b'IMG "1".jpg', 41, K, 1, 0, 0, None, True, why="a name with quotes is escaped")
    go(b"back\\slash.jpg", 1, K, 1, 0, 0, None, True, why="and so is a backslash")
    go(b"IMG 1 (1).jpg", 1, K, 1, 0, 0, None, True,
       why="a ruling 20 name: spaces and parens ride the row as they are")
    go(b"a\xe9.jpg", 1, K, 1, 0, 0, None, True,
       why="a high byte is copied: the row came from an index that accepted it")
    n = go(*ROW, (4183552, 0.62, 0.41, 2.3, 0), True, cap=None, why="the crop's numbers are %.9g")
    check(b'"cx":0.620000005' in pd(d.ask("row 1 4096 " + pe(b"a.jpg") + " 4183552 " + K +
                                         " 1 0 0 4183552,%08x,%08x,%08x,0" % (bits(0.62),
                                                                              bits(0.41),
                                                                              bits(2.3))).split(" ", 2)[2]),
          "the crop's cx prints nine significant digits, as §3 prints them")
    w, _ = ref_row(b"a.jpg", 41, K, 1, 0, 0, None, True, 1 << 20)
    go(b"a.jpg", 41, K, 1, 0, 0, None, True, cap=w, why="a cap of exactly the length fits")
    go(b"a.jpg", 41, K, 1, 0, 0, None, True, cap=w - 1, why="and one byte short answers 0")
    go(b"a.jpg", 41, K, 1, 0, 0, (41, 0.5, 0.5, 1, 0), True, cap=64,
       why="with a crop, the same refusal at the old cap")
    go(b"a" * 55, 1, K, 1, 0, 0, None, True, cap=1, why="cap 1 is never enough")

    rnd3 = random.Random(11071)
    for i in range(14):
        name = bytes(rnd3.choice(b"abAB019 ._-()~") for _ in range(rnd3.randint(1, 55)))
        if name[:1] == b"." or name[-1:] in (b" ", b"."):
            name += b"jpg"
        size = rnd3.choice([1, 4194304, 4294967295, 466])
        status, reason, fails_n = rnd3.randint(0, 4), rnd3.randint(0, 7), rnd3.randint(0, 255)
        crop = rnd3.choice([None, (size, 0.5, 0.5, 1, 0), (size + 1, 0.25, 0.75, 4.5, 3),
                            (size, 0.0, 1.0, 16.0, 2)])
        first = rnd3.random() < 0.5
        cap = rnd3.choice([1 << 12, 1 << 12, rnd3.randint(20, 130)])
        wlen, wexp = ref_row(name, size, K, status, reason, fails_n, crop, first, cap)
        cs = "-" if crop is None else "%d,%08x,%08x,%08x,%d" % (
            crop[0], bits(crop[1]), bits(crop[2]), bits(crop[3]), crop[4])
        r = d.ask("row %d %d %s %d %s %d %d %d %s" % (1 if first else 0, cap, pe(name), size, K,
                                                      status, reason, fails_n, cs)).split(" ", 2)
        check(int(r[1]) == wlen and (wlen == 0 or pd(r[2]) == wexp),
              "gal_list_row fuzz %r size %d crop %s cap %d -> %d" % (name, size, crop, cap, wlen))



# ---------------------------------------------------------------------------------------
# The mutants. Each is a text replacement on the shipped .c, anchored on text that must
# appear exactly once: if the code moves, the runner prints the anchor's count rather than
# passing quietly. Every one is a guard somebody could plausibly "simplify" away, and each
# must turn a check above red. A mutant that will not compile counts as caught too: the
# compiler is holding a guard someone else would have had to notice by eye.
# ---------------------------------------------------------------------------------------
MUTATIONS = [
    ("q_raw: the twice-or-more refusal gone",
     "        if (found) return -1;                    /* the key twice or more: no answer */\n",
     ""),
    ("q_raw: a whole key match becomes a prefix match",
     "    return kl == n && memcmp(seg, key, kl) == 0;",
     "    return kl <= n && memcmp(seg, key, kl) == 0;"),
    ("q_raw: the cap becomes a hint",
     "        if (vl + 1 > cap) return -1;             /* the value does not fit cap - 1 */",
     "        if (vl + 1 > cap * 4) return -1;"),
    ("q_raw: a key with no '=' is absence, not a present empty value",
     "    *val = eq ? eq + 1 : p + seg;\n    *vlen = eq ? seg - *klen - 1 : 0;",
     "    if (!eq) { *pp = amp ? amp + 1 : p + seg; return q_seg(pp, key, klen, val, vlen); }\n"
     "    *val = eq + 1;\n    *vlen = seg - *klen - 1;"),
    ("pct_decode: a second decode pass over its own output",
     "    out[o] = '\\0';\n    return true;\n}",
     "    out[o] = '\\0';\n    return gal_pct_decode(out, out, cap);\n}"),
    ("pct_decode: a decoded NUL accepted",
     "        if (v == 0) return false;                              /* NUL is in no value */\n",
     ""),
    ("pct_decode: a bad escape passed through as a literal",
     "        if (a < 0 || b < 0) return false;                      /* a short or non-hex escape */",
     "        if (a < 0 || b < 0) { if (o + 1 >= cap) return false; out[o++] = *p; continue; }"),
    ("pct_decode: '+' decodes to a space, as an HTML form would",
     "            out[o++] = *p;\n            continue;",
     "            out[o++] = (*p == '+') ? ' ' : *p;\n            continue;"),
    ("q_name: the 3 x 55 raw cap gone",
     "        if (vl > GAL_NAME_RAW_MAX) return GAL_Q_BAD_NAME;      /* past 3 * 55 raw bytes */\n",
     ""),
    ("q_name: a bad escape reported as a bad name",
     "        return GAL_Q_BAD_ESCAPE;",
     "        return GAL_Q_BAD_NAME;"),
    ("q_name: out written even on the refusal",
     "    if (!gal_photo_path_ok(dec)) return GAL_Q_BAD_NAME;    /* gal8-3: a folder photo's path */",
     "    if (!gal_photo_path_ok(dec)) {\n"
     "        strncpy(out, dec, ORB_GAL_NAME_MAX - 1);\n"
     "        out[ORB_GAL_NAME_MAX - 1] = '\\0';\n"
     "        return GAL_Q_BAD_NAME;\n    }"),
    ("upload_name_ok: the .tmp check turns case-sensitive",
     "    if (ci_has(name, \".tmp\")) return false;     /* the worker's walk would never show it */",
     "    if (strstr(name, \".tmp\")) return false;"),
    ("upload_name_ok: the extension may hide anywhere in the name",
     "    return ci_ends(name, \".jpg\") || ci_ends(name, \".jpeg\");",
     "    return ci_has(name, \".jpg\") || ci_ends(name, \".jpeg\");"),
    ("upload_name_ok: the extension stops being case-insensitive",
     "        if (lc(s[sl - nl + i]) != low[i]) return false;",
     "        if (s[sl - nl + i] != low[i]) return false;"),
    ("upload_name_ok: the photo name rule itself skipped",
     "    if (!gal_photo_path_ok(name)) return false;     /* gal8: `<album>/<name>` files it there */\n    if (ci_has(name",
     "    if (name == NULL) return false;\n    if (ci_has(name"),
    ("q_part: the words compared before decoding",
     "    if (!strcmp(val, \"orig\")) return GAL_PART_ORIG;\n"
     "    if (!strcmp(val, \"preview\")) return GAL_PART_PREVIEW;\n"
     "    if (!strcmp(val, \"crop\")) return GAL_PART_CROP;",
     "    if (!strcmp(raw, \"orig\")) return GAL_PART_ORIG;\n"
     "    if (!strcmp(raw, \"preview\")) return GAL_PART_PREVIEW;\n"
     "    if (!strcmp(raw, \"crop\")) return GAL_PART_CROP;"),
    ("part_cap: preview moved down to crop's cap",
     "    case GAL_PART_PREVIEW: return 512u * 1024u;",
     "    case GAL_PART_PREVIEW: return 256u * 1024u;"),
    ("part_cap: GAL_PART_NONE answers a cap of its own",
     "    default:               return 0;                        /* GAL_PART_NONE */",
     "    default:               return 16u * 1024u * 1024u;"),
    ("body_gate: Transfer-Encoding ignored when a Content-Length is set",
     "    if (has_transfer_encoding) return GAL_BODY_CHUNKED;      /* whatever Content-Length says */",
     "    if (has_transfer_encoding && content_len == 0) return GAL_BODY_CHUNKED;"),
    ("body_gate: a body exactly at the cap refused (> becomes >=)",
     "    if (content_len > cap) return GAL_BODY_TOO_LARGE;",
     "    if (content_len >= cap) return GAL_BODY_TOO_LARGE;"),
    ("body_gate: a zero Content-Length allowed to stand",
     "    if (content_len == 0) return GAL_BODY_NO_LENGTH;",
     "    if (content_len == 0 && cap == 0) return GAL_BODY_NO_LENGTH;"),
    ("jpeg_head_ok: two bytes is a JPEG",
     "    return p != NULL && n >= 3 && p[0] == 0xFFu && p[1] == 0xD8u && p[2] == 0xFFu;",
     "    return p != NULL && n >= 2 && p[0] == 0xFFu && p[1] == 0xD8u;"),
    ("jpeg_head_ok: the third byte unchecked",
     "    return p != NULL && n >= 3 && p[0] == 0xFFu && p[1] == 0xD8u && p[2] == 0xFFu;",
     "    return p != NULL && n >= 3 && p[0] == 0xFFu && p[1] == 0xD8u;"),
    ("crop_body: the cut key names nothing",
     "            snprintf(s_cut_key, sizeof s_cut_key, \"%s\", t.key);",
     "            s_cut_key[0] = '\\0';"),
    ("crop_body: the duplicate-member check gone",
     "        if (seen[m]) return cb_no(GAL_CB_DUPLICATE, CB_NAME[m], field);\n",
     ""),
    ("crop_body: the number-and-finite guard gone",
     "    if (type != ORB_JSON_NUM || !isfinite(d)) return false;",
     "    /* (mutant) */"),
    ("crop_body: zoom's upper bound gone",
     "    case CB_ZOOM: return d >= 1.0 && d <= 16.0;",
     "    case CB_ZOOM: return d >= 1.0;"),
    ("crop_body: cy's bounds gone",
     "    case CB_CY:   return d >= 0.0 && d <= 1.0;\n",
     "    case CB_CY:   return true;\n"),
    ("crop_body: rot accepts a fraction",
     "    default:      return d >= 0.0 && d <= 3.0 && d == floor(d);   /* CB_ROT */",
     "    default:      return d >= 0.0 && d <= 3.0;"),
    ("crop_body: rot may be 4, the reader takes mod 4",
     "    default:      return d >= 0.0 && d <= 3.0 && d == floor(d);   /* CB_ROT */",
     "    default:      return d >= 0.0 && d <= 4.0 && d == floor(d);"),
    ("crop_body: size 0 accepted",
     "    case CB_SIZE: return d >= 1.0 && d <= 4294967295.0 && d == floor(d);",
     "    case CB_SIZE: return d >= 0.0 && d <= 4294967295.0 && d == floor(d);"),
    ("crop_body: a size past uint32 accepted",
     "    case CB_SIZE: return d >= 1.0 && d <= 4294967295.0 && d == floor(d);",
     "    case CB_SIZE: return d >= 1.0 && d == floor(d);"),
    ("crop_body: a nested container skipped and then counted as zero",
     "        if (r == ORB_JSON_OBJ || r == ORB_JSON_ARR)   /* a nested container is not a value */\n"
     "            r = orb_json_skip(&j);                    /* read whole, so the next key stays a key */",
     "        if (r == ORB_JSON_OBJ || r == ORB_JSON_ARR)\n"
     "        {   orb_json_skip(&j); t.num = 0.0; r = ORB_JSON_NUM; }"),
    ("crop_body: trailing bytes after the object accepted",
     "    for (const char *p = j.p; p < j.end; p++) {\n"
     "        const char c = *p;\n"
     "        if (c == ' ' || c == '\\t' || c == '\\n' || c == '\\r') continue;\n"
     "        return GAL_CB_BAD_JSON;\n    }",
     "    (void)j.p;"),
    ("crop_body: the auto-mix check gone (auto beside numbers is auto)",
     "        if (seen[CB_CX] || seen[CB_CY] || seen[CB_ZOOM] || seen[CB_ROT])\n"
     "            return cb_no(GAL_CB_UNKNOWN, CB_NAME[CB_AUTO], field);\n",
     ""),
    ("crop_body: an auto body with no size answers AUTO anyway",
     "        if (!seen[CB_SIZE])\n            return cb_no(GAL_CB_MISSING, CB_NAME[CB_SIZE], field);\n",
     ""),
    ("crop_body: AUTO answers OK, so the handler stores the geometry it was not given",
     "        out->auto_crop = true;\n        return GAL_CB_AUTO;",
     "        out->auto_crop = true;\n        return GAL_CB_OK;"),
    ("crop_body: AUTO leaves the caller's geometry standing",
     "        memset(out, 0, sizeof *out);                   /* \u00a75: AUTO carries no geometry */\n",
     ""),
    ("crop_body: MISSING names the last short member, not the first",
     "    for (int i = 0; i <= CB_ROT; i++)\n        if (!seen[i]) return cb_no(GAL_CB_MISSING, CB_NAME[i], field);",
     "    for (int i = CB_ROT; i >= CB_SIZE; i--)\n        if (!seen[i]) return cb_no(GAL_CB_MISSING, CB_NAME[i], field);"),
    ("crop_body: an array body is a JSON error, not a shape refusal",
     "        return r == ORB_JSON_ARR ? GAL_CB_NOT_OBJECT : GAL_CB_BAD_JSON;",
     "        return GAL_CB_BAD_JSON;"),
    ("crop_body: the root's close accepted wherever it lands",
     "        if (r == ORB_JSON_OBJ_END) break;                     /* the root closed */\n",
     "        if (r == ORB_JSON_OBJ_END && seen[CB_SIZE] && seen[CB_ROT]) break;\n"),
    ("json_esc: the quote stops being escaped",
     "        if (c == '\"' || c == '\\\\') { tmp[0] = '\\\\'; tmp[1] = (char)c; k = 2; }",
     "        if (c == '\\\\') { tmp[0] = '\\\\'; tmp[1] = (char)c; k = 2; }"),
    ("json_esc: a control byte passes through raw",
     "        else if (c < 0x20) k = snprintf(tmp, sizeof tmp, \"\\\\u%04X\", c);",
     "        else if (c < 0x20) k = 1;"),
    ("json_esc: the NUL's room not counted",
     "        if (k <= 0 || o + (size_t)k + 1 > cap) return 0;    /* no room: nothing is promised */",
     "        if (k <= 0 || o + (size_t)k > cap) return 0;"),
    ("status_word: parked prints ready",
     "    case GAL_PARKED:  return \"parked\";",
     "    case GAL_PARKED:  return \"ready\";"),
    ("status_word: the past-the-enum answer is the empty string",
     "    case GAL_PARKED:  return \"parked\";\n    default:          return \"?\";",
     "    case GAL_PARKED:  return \"parked\";\n    default:          return \"\";"),
    ("status_word: unsupported shortened to unsup",
     "    case GAL_UNSUP:   return \"unsupported\";",
     "    case GAL_UNSUP:   return \"unsup\";"),
    ("reason_word: unsupported_jpeg shortened",
     "    case GAL_R_UNSUPPORTED_JPEG: return \"unsupported_jpeg\";",
     "    case GAL_R_UNSUPPORTED_JPEG: return \"unsupported\";"),
    ("reason_word: the empty reason says none",
     "    case GAL_R_NONE:             return \"\";",
     "    case GAL_R_NONE:             return \"none\";"),
    ("list_row: the crop's size identity dropped",
     "    const bool joined = crop != NULL && crop->crop.size == row->size;",
     "    const bool joined = crop != NULL;"),
    ("list_row: a row that is not the first loses its comma",
     "                           first ? \"\" : \",\", esc, row->size, row->key,",
     "                           \"\", esc, row->size, row->key,"),
    ("list_row: the crop's floats lose three digits",
     "        snprintf(cropstr, sizeof cropstr, \"{\\\"cx\\\":%.9g,\\\"cy\\\":%.9g,\\\"zoom\\\":%.9g,\\\"rot\\\":%d}\",",
     "        snprintf(cropstr, sizeof cropstr, \"{\\\"cx\\\":%.6g,\\\"cy\\\":%.6g,\\\"zoom\\\":%.6g,\\\"rot\\\":%d}\","),
    ("list_row: a short cap writes what it can",
     "    if (k <= 0 || (size_t)k + 1 > cap) return 0;\n    memcpy(out, tmp, (size_t)k + 1);",
     "    if (k <= 0) return 0;\n    memcpy(out, tmp, (size_t)k + 1);"),
    ("list_row: the key loses its quotes",
     "\\\"key\\\":\\\"%.12s\\\",",
     "\\\"key\\\":%.12s,"),
    ("list_row: the status word stops being looked up",
     "                           gal_status_word(row->status), gal_reason_word(row->reason),",
     "                           \"ready\", gal_reason_word(row->reason),"),
    # ---- gal8-3: the display path at name=, and the album routes' body grammar ----
    ("q_name: a folder photo's path is refused again (the bare-name rule)",
     "    if (!gal_photo_path_ok(dec)) return GAL_Q_BAD_NAME;    /* gal8-3: a folder photo's path */",
     "    if (!gal_photo_name_ok(dec)) return GAL_Q_BAD_NAME;"),
    ("album body: a member the route does not take is let in",
     "        if (m < 0 || !(want & (1u << m))) return GAL_AB_UNKNOWN;",
     "        if (m < 0) return GAL_AB_UNKNOWN;"),
    ("album body: a second spelling of a member overwrites the first",
     "        if (out->seen & (1u << m)) return GAL_AB_DUPLICATE;\n", ""),
    ("album body: a value that is not a string is taken",
     "        if (r != ORB_JSON_STR) return GAL_AB_BAD_VALUE;   /* a container too: no skip owed */",
     "        if (r == ORB_JSON_ERROR) return GAL_AB_BAD_VALUE;"),
    ("album body: a long string is cut to a name instead of refused as one",
     '            memcpy(dst, "/", 2);              /* a string no name can be: the route\'s "bad name" */',
     '            { memcpy(dst, t.str, ORB_GAL_NAME_MAX - 1); dst[ORB_GAL_NAME_MAX - 1] = 0; }'),
    ("album body: the tail after the object is never read",
     "        if (c == ' ' || c == '\\t' || c == '\\n' || c == '\\r') continue;\n        return GAL_AB_BAD_JSON;\n    }\n    if (out->seen != want)",
     "        if (c == ' ' || c == '\\t' || c == '\\n' || c == '\\r') continue;\n    }\n    if (out->seen != want)"),
    ("album body: a missing member passes",
     "    if (out->seen != want) return GAL_AB_MISSING;\n", ""),
    ("album body: an array root reads as broken JSON, not as the wrong shape",
     "    if (r != ORB_JSON_OBJ) return r == ORB_JSON_ARR ? GAL_AB_NOT_OBJECT : GAL_AB_BAD_JSON;",
     "    if (r != ORB_JSON_OBJ) return GAL_AB_BAD_JSON;"),
    ("album body: out is not zeroed first (an absent member reads as garbage)",
     "    if (out == NULL) return GAL_AB_BAD_JSON;\n    memset(out, 0, sizeof *out);",
     "    if (out == NULL) return GAL_AB_BAD_JSON;"),
]


# ---------------------------------------------------------------------------------------
# Running it: the checks, or the mutants.
# ---------------------------------------------------------------------------------------
CHECK_GROUPS = (ck_contract, ck_qraw, ck_decode, ck_name, ck_upload, ck_part, ck_gate,
                ck_jhead, ck_nulls, ck_crop, ck_cropfuzz, ck_esc, ck_words, ck_row, ck_abody)


def run_all(d):
    for fn in CHECK_GROUPS:
        fn(d)


def build_src(src, exe, tmp):
    """Compile the driver with `src` standing in for orb_photo_req.c. None on success, the
    first compiler error line otherwise (a mutant that will not compile is a guard the
    compiler holds — the runner says which mutants did that, so it cannot hide a typo)."""
    import shlex
    csrc = os.path.join(tmp, "drv.c")
    with open(csrc, "w") as f:
        f.write(DRIVER_A + DRIVER_B)
    creq = os.path.join(tmp, "req_mutant.c")
    with open(creq, "w") as f:
        f.write(src)
    cmd = ["gcc", "-std=c11", "-O1", "-Wall", "-Wextra", "-Werror", "-D_GNU_SOURCE",
           "-fsanitize=address,undefined"]
    for i in INC:
        cmd += ["-I", i]
    cmd += [creq, FMT_C, JSON_C, csrc, "-lm", "-o", exe]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        for line in r.stderr.splitlines():
            if "error:" in line:
                return line.strip()[:200]
        return "gcc rc %d: %s" % (r.returncode, " ".join(shlex.quote(x) for x in cmd)[:200])
    return None


def reset():
    global checks, fails
    checks = fails = 0
    EXTRA.pop("line", None)


def run_mutations(tmp, exe):
    """Every mutant must bite. A mutant bites when the checks go red, when the driver dies on
    it (an out-of-bounds write ASAN sees before any answer arrives), or when it will not
    compile at all. One that changes nothing is printed, and the exit code says so."""
    src = open(REQ_C).read()
    caught = 0
    for label, old, new in MUTATIONS:
        n = src.count(old)
        if n != 1:
            print("MISSED %s (the anchor appears %d times — the code moved)" % (label, n))
            continue
        err = build_src(src.replace(old, new, 1), exe, tmp)
        if err is not None:
            caught += 1
            print("caught (compile)  %s\n        %s" % (label, err))
            continue
        reset()
        FIRST.clear()
        why = "the driver died on %s" % EXTRA.get("line", "?")
        try:
            d = Driver(exe)
            run_all(d)
            d.close()
            why = "%d checks went red, first: %s%s" % (fails, FIRST["why"][:130],
                    "" if not FIRST.get("line") else "  (at " + str(FIRST["line"])[:90] + ")")
        except BaseException:
            fails = 1                             # ASAN, or the pipe closing mid-answer
        if fails:
            caught += 1
            print("caught            %s — %s" % (label, why))
        else:
            print("MISSED            %s" % label)
    print("mutants caught %d/%d" % (caught, len(MUTATIONS)))
    return 0 if caught == len(MUTATIONS) else 1


def run_handlers(tmp):
    """part 2, whole: the shipped handler file through the fixture, the §8 lints, the tz
    count's proof, and the build without the card."""
    exe2 = os.path.join(tmp, "fxdrv")
    err = fx_build(tmp, exe2)
    if err is not None:
        print("the shipped orb_photo_http.c does not compile in the fixture: " + err)
        return 1
    f = FxD(exe2)
    run_all2(f)
    f.close()
    ck_lints()
    ck_tzcount(tmp)
    exe3 = os.path.join(tmp, "fxdrv_off")
    err = fx_build(tmp, exe3, sd_on=False)
    if err is not None:
        check(False, "the SD-off build of the route file must compile: " + err)
    else:
        g = FxD(exe3)
        check(g.reg == 0, "a build without CONFIG_ORB_SD_ENABLE registers none (§6)")
        check(g.slug == "-" and g.cap == -1, "…and the registry never hears a slug or a permission there")
        r = g.rereg(0)
        check(r.get("regrc") == "0" and r.get("nreg") == "0",
              "…and orb_photo_http_init still answers ESP_OK")
        check(g.call(URIS["list"]).get("found") == "0", "…so every gallery URL 404s there")
        g.close()
    return 0


def main(argv):
    os.environ.setdefault("UBSAN_OPTIONS", "halt_on_error=1:print_summary=1")
    os.environ.setdefault("ASAN_OPTIONS", "detect_leaks=1:print_summary=1")
    tmp = tempfile.mkdtemp(prefix="host_photo_http")
    exe = os.path.join(tmp, "drv")
    if "--mutations" in argv:
        rc = run_mutations(tmp, exe)
        return run_mutations2(tmp, os.path.join(tmp, "fxdrv")) or rc
    err = build_src(open(REQ_C).read(), exe, tmp)
    if err is not None:
        print("the shipped orb_photo_req.c does not compile: " + err)
        return 1
    d = Driver(exe)
    run_all(d)
    d.close()
    rc2 = run_handlers(tmp)
    print("http: %d/%d checks, %d failed" % (checks - fails, checks, fails))
    return 1 if (fails or rc2) else 0


# =======================================================================================
# Part 2 (gal3-4): the four GET handlers, through the design §8 fixture. orb_photo_http.c
# is compiled VERBATIM against stub esp_http_server.h / orb_sd.h / orb_jobs.h / orb_theme.h
# / sdkconfig.h that this file writes into its temp dir, beside a real directory tree
# standing for /sd and fakes of the orb_photo_* API that answer scripted rows and crops.
# The registration is driven for real — the captured table is what the cases dispatch
# through — so a dropped table row or an unregistered route answers found=0, and the
# lock rule bites at run time: the fakes count any card call outside a hold and any
# httpd_resp_* inside one. The §8 lints over the source run below, in python, over the
# shipped file.
# =======================================================================================
HTTP_C, HTTP_H = P("main", "gallery", "orb_photo_http.c"), P("main", "gallery", "orb_photo_http.h")
for _p in (HTTP_C, HTTP_H):
    if not os.path.exists(_p):
        sys.exit("missing " + _p + " — the checks below have no fallback")

STUBS = {}
STUBS["sdkconfig.h"] = '#define CONFIG_ORB_SD_ENABLE @SD@\n'
STUBS["esp_err.h"] = r"""
#pragma once
#include <stdint.h>
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_FAIL -1
#define ESP_ERR_NO_MEM 0x101
#define ESP_ERR_INVALID_ARG 0x102
#define ESP_ERR_INVALID_SIZE 0x104
#define ESP_ERR_INVALID_STATE 0x103
#define ESP_ERR_NOT_FOUND 0x105
#define ESP_ERR_NOT_SUPPORTED 0x106
#define ESP_ERR_TIMEOUT 0x107
#define ESP_ERR_HTTPD_RESULT_TRUNC 0xB004
const char *esp_err_to_name(esp_err_t e);
"""
STUBS["esp_system.h"] = "#pragma once\n#define EXT_RAM_BSS_ATTR\n"
STUBS["esp_heap_caps.h"] = r"""
#pragma once
#include <stddef.h>
#define MALLOC_CAP_SPIRAM (1u << 11)
#define MALLOC_CAP_8BIT (1u << 2)
void *heap_caps_malloc(size_t n, int flags);
void *heap_caps_calloc(size_t a, size_t b, int flags);
void heap_caps_free(void *p);
"""
STUBS["esp_log.h"] = r"""
#pragma once
#include <stdio.h>
void fx_logf(const char *fmt, ...);
#define ESP_LOGE(tag, ...) ((void)(tag), fx_logf(__VA_ARGS__))
#define ESP_LOGW(tag, ...) ((void)(tag), fx_logf(__VA_ARGS__))
#define ESP_LOGI(tag, ...) ((void)(tag), fx_logf(__VA_ARGS__))
"""
STUBS["esp_http_server.h"] = r"""
#pragma once
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"
typedef void *httpd_handle_t;
typedef struct httpd_req { int fx; size_t content_len; } httpd_req_t;
typedef enum { HTTP_GET = 1, HTTP_POST = 2 } httpd_method_t;
typedef esp_err_t (*httpd_handler_t)(httpd_req_t *req);
typedef struct {
    const char *uri;
    httpd_method_t method;
    httpd_handler_t handler;
    void *user_ctx;
} httpd_uri_t;
esp_err_t httpd_register_uri_handler(httpd_handle_t server, const httpd_uri_t *uri);
esp_err_t httpd_req_get_url_query_str(httpd_req_t *req, char *buf, size_t len);
esp_err_t httpd_resp_set_status(httpd_req_t *req, const char *fmt);
esp_err_t httpd_resp_set_type(httpd_req_t *req, const char *fmt);
esp_err_t httpd_resp_set_hdr(httpd_req_t *req, const char *name, const char *val);
esp_err_t httpd_resp_send_chunk(httpd_req_t *req, const char *buf, size_t len);
esp_err_t httpd_resp_sendstr(httpd_req_t *req, const char *str);
int httpd_req_recv(httpd_req_t *req, char *buf, size_t len);
int httpd_req_get_hdr_value_len(httpd_req_t *req, const char *field);
"""
STUBS["orb_sd.h"] = r"""
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
#define ORB_SD_BASE "/sd"
void orb_sd_lock(void);
void orb_sd_unlock(void);
bool orb_sd_usb_owned(void);
bool orb_sd_write_begin(void);
void orb_sd_write_end(void);
bool orb_sd_mounted(void);
esp_err_t orb_sd_ensure_mounted(void);
void orb_sd_space(uint64_t *out_total, uint64_t *out_free);
void orb_sd_note_write(void);
"""
STUBS["orb_jobs.h"] = r"""
#pragma once
#include <stdbool.h>
bool orb_jobs_busy(void);
"""
STUBS["orb_theme.h"] = r"""
#pragma once
#include <stdbool.h>
bool orb_theme_upload_busy(void);
"""
STUBS["orb_page.h"] = r"""
#pragma once
#include <stddef.h>
#include "esp_err.h"
#include "esp_http_server.h"
typedef struct {
    const char *path;
    httpd_method_t method;
    esp_err_t (*handler)(httpd_req_t *req);
} orb_page_route_t;
esp_err_t orb_page_routes_add(const char *slug, const orb_page_route_t *routes, size_t n);
esp_err_t orb_page_routes_add_cap(unsigned cap, const orb_page_route_t *routes, size_t n);
const char *orb_page_route_slug(void);
"""
STUBS["orb_page_os.h"] = r"""
#pragma once
#include "esp_err.h"
#include "esp_http_server.h"
void orb_page_os_abort(httpd_req_t *req);
"""
STUBS["esp_timer.h"] = "#pragma once\n#include <stdint.h>\nint64_t esp_timer_get_time(void);\n"


def fx_write_stubs(dirn, sd_on):
    os.makedirs(dirn, exist_ok=True)
    for name, text in STUBS.items():
        if name == "sdkconfig.h":
            text = text.replace("@SD@", "1" if sd_on else "0")
        with open(os.path.join(dirn, name), "w") as f:
            f.write(text)


def fx_build(tmp, exe, sd_on=True, http_src=None):
    """Compile part 2's driver with the shipped orb_photo_http.c, or `http_src` standing in
    for it. The stub directory leads -I so orb_sd.h and friends are the fixture's."""
    import shlex
    stub = os.path.join(tmp, "stub")
    fx_write_stubs(stub, sd_on)
    csrc = os.path.join(tmp, "fxdrv.c")
    with open(csrc, "w") as f:
        f.write(FX_SRC)
    ch = http_src if http_src is not None else open(HTTP_C).read()
    chttp = os.path.join(tmp, "http_mutant.c")
    with open(chttp, "w") as f:
        f.write(ch)
    cmd = ["gcc", "-std=c11", "-O1", "-Wall", "-Wextra", "-Werror", "-D_GNU_SOURCE",
           "-fsanitize=address,undefined",
           "-Wl,--wrap=open", "-Wl,--wrap=stat", "-Wl,--wrap=fstat",
           "-Wl,--wrap=read", "-Wl,--wrap=close", "-Wl,--wrap=write",
           "-Wl,--wrap=unlink", "-Wl,--wrap=rename", "-Wl,--wrap=mkdir",
           "-Wl,--wrap=readdir", "-Wl,--wrap=rmdir", "-Wl,--wrap=opendir"]
    for i in [stub] + INC:
        cmd += ["-I", i]
    cmd += ["-I", P("main", "page")]
    cmd += [chttp, csrc, REQ_C, FMT_C, JSON_C, TREE_C, RULES_C, "-lm", "-o", exe]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        for line in r.stderr.splitlines():
            if "error:" in line:
                return line.strip()[:200]
        return "gcc rc %d: %s" % (r.returncode, " ".join(shlex.quote(x) for x in cmd)[:200])
    return None


FX_SRC = r"""
/* host_photo_http_test.py part 2's driver: the fakes, the stub httpd, and a line protocol.
 * orb_photo_http.c is linked verbatim; registration and dispatch go through the captured
 * table. Counters: holds and depth in the orb_sd fakes; violations counted where the design
 * forbids them — a card call with no hold, or an httpd_resp_* inside one. */
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>

#include "sdkconfig.h"
#include "esp_err.h"
#include "esp_heap_caps.h"
#include "esp_http_server.h"
#include "esp_log.h"

#include "orb_app.h"
#include "orb_jobs.h"
#include "orb_page.h"
#include "orb_page_os.h"
#include "orb_photo.h"
#include "orb_photo_fmt.h"
#include "orb_photo_http.h"
#include "orb_photos.h"
#include "orb_sd.h"
#include "orb_theme.h"

_Static_assert(ORB_GAL_MAX_FILES == 2048 && ORB_GAL_KEY_HEX == 12 && ORB_GAL_NAME_MAX == 56,
               "the caps the handlers lean on");

/* ---- fixture state */
static char fx_root[128];
static char fx_rslug[32] = "album_app";     /* §71: the route's own app, as the page server hands it */
static int fx_rslug_null;                   /* 1: orb_page_route_slug() answers NULL */
static int fx_cap = -1;                     /* the permission the routes registered by */
static int fx_claims, fx_unclaims, fx_claimrc; /* §71: the route windows, and a forced refusal */
static char fx_claimed[32];
/* §71: a file call that lands in another app's images tree — the witness the isolation checks
 * read. Every wrapped path passes here, mapped or not. */
static int fx_foreign;
static char fx_foreign_last[200];
static void fx_witness(const char *path)
{
    const char *at = path ? strstr(path, "/images/") : NULL;
    if (at == NULL) return;
    at += 8;
    const size_t n = strlen(fx_rslug);
    if (strncmp(at, fx_rslug, n) == 0 && (at[n] == '/' || at[n] == '\0')) return;
    fx_foreign++;
    snprintf(fx_foreign_last, sizeof fx_foreign_last, "%.190s", at);
}
/* §71: the routes build /sd/images/<slug>/...; on the host /sd is fx_root. */
static const char *fx_sd(const char *path, char *buf, size_t n)
{
    fx_witness(path);
    if (path != NULL && strncmp(path, "/sd/", 4) == 0) { snprintf(buf, n, "%s/%s", fx_root, path + 4); return buf; }
    return path;
}
static orb_photo_row_t fx_rows[64];
static int fx_nrows;
static gal_crop_ent_t fx_crops[16];
static int fx_ncrops;
static int fx_crops_mode;                          /* crops_load: -1, or fx_ncrops rows */
static char fx_query[4300];
static int fx_qcap = 4096;
static uint32_t fx_gen, fx_unnamed_n;
static int fx_rowcount;                            /* orb_photo_rows' answer, above the seed */
static int fx_usb, fx_mounted = 1, fx_ensure_rc, fx_jobs, fx_theme, fx_nomem;
static long fx_readfail = -1;

/* ---- per-call counters (track=1 only while a handler runs) */
static int fx_track, fx_depth, fx_maxdepth, fx_viol, fx_holds, fx_opens, fx_ncard;
static int fx_pagecards;                      /* orb_photo_page_card: the page's card lease */
void orb_photo_page_card(void) { fx_pagecards++; }
static long fx_rd_total;
static int fx_sendfail, fx_sendn;

/* ---- captured response */
static char fx_status[64], fx_ctype[64], fx_cc[64], fx_xniff[32];
static char *fx_body;
static size_t fx_body_n, fx_body_cap = 1u << 20;
static int fx_legs, fx_term;
static char fx_chunks[96];

/* ---- registration capture: the rows orb_page_routes_add was handed */
static orb_page_route_t fx_reg[32];
static char fx_slug[40];
static int fx_nreg, fx_ncalls, fx_regfail;
static int fx_sealed, fx_brow = -1, fx_qforced;   /* the seal, a bad row, the query's verdict */
static int fx_aborts;                              /* orb_page_os_abort calls */
static char fx_logbuf[4096];
static size_t fx_logn;
static httpd_req_t fx_req;

static void *xmalloc(size_t n)
{
    void *p = malloc(n);
    if (!p) { fprintf(stderr, "fixture out of memory\n"); exit(2); }
    return p;
}

static int pct_dec(char *s)                        /* decode %XX in place; answer length */
{
    char *r = s, *w = s;
    while (*r) {
        if (*r == '%' && isxdigit((unsigned char)r[1]) && isxdigit((unsigned char)r[2])) {
            const int a = tolower(r[1]), b = tolower(r[2]);
            *w++ = (char)(((a <= '9' ? a - '0' : a - 'a' + 10) << 4) |
                          ((b <= '9' ? b - '0' : b - 'a' + 10)));
            r += 3;
        } else *w++ = *r++;
    }
    *w = 0;
    return (int)(w - s);
}

static void pct_putn(const char *label, const char *b, size_t n)   /* binary-safe */
{
    printf(" %s=", label);
    for (size_t i = 0; i < n; i++) {
        unsigned char c = (unsigned char)b[i];
        if (isalnum(c) || strchr("._+-", c)) putchar(c);
        else printf("%%%02X", c);
    }
}

static void pct_put(const char *label, const char *s)                  /* "%s=<pct>" */
{
    pct_putn(label, s, strlen(s));
}

const char *esp_err_to_name(esp_err_t e)
{
    static char b[24];
    snprintf(b, sizeof b, "err:%d", e);
    return b;
}

void fx_logf(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    const int n = vsnprintf(fx_logbuf + fx_logn, sizeof fx_logbuf - fx_logn, fmt, ap);
    va_end(ap);
    if (n > 0)
        fx_logn += (size_t)n < sizeof fx_logbuf - fx_logn - 1
                       ? (size_t)n : sizeof fx_logbuf - fx_logn - 1;
}

void *heap_caps_malloc(size_t n, int flags) { (void)flags; return fx_nomem ? NULL : malloc(n); }
void *heap_caps_calloc(size_t a, size_t b, int flags) { (void)flags; return calloc(a, b); }
void heap_caps_free(void *p) { free(p); }

/* The registry's stand-in, faithful to orb_page.c's verdicts (design 3.4), cleared per boot
 * (the real s_reg clears at orb_page_init; each `reset` here stands for a boot). fx_brow
 * stands for a bad row: the real gate validates the whole table before storing any of
 * it, so a table with one bad row goes up as a whole refusal. fx_regfail stands for the
 * table being full by the time this slug asks. */
/* §71.4: the photo routes register by permission; the capture keeps the same rules. */
esp_err_t orb_page_routes_add_cap(unsigned cap, const orb_page_route_t *routes, size_t n)
{
    fx_ncalls++;
    if (fx_sealed) return ESP_ERR_INVALID_STATE;
    if (routes == NULL || n == 0 || cap >= 32) return ESP_ERR_INVALID_ARG;
    if (fx_cap >= 0) return ESP_ERR_INVALID_ARG;                 /* a permission registers once */
    if (fx_brow >= 0 && (size_t)fx_brow < n) return ESP_ERR_INVALID_ARG;
    if (fx_regfail == fx_ncalls) return ESP_ERR_NO_MEM;
    fx_cap = (int)cap;
    for (size_t i = 0; i < n && fx_nreg < 32; i++)
        fx_reg[fx_nreg++] = routes[i];
    return ESP_OK;
}
const char *orb_page_route_slug(void) { return fx_rslug_null ? NULL : fx_rslug; }

esp_err_t orb_page_routes_add(const char *slug, const orb_page_route_t *routes, size_t n)
{
    fx_ncalls++;
    if (fx_sealed) return ESP_ERR_INVALID_STATE;
    if (slug == NULL || routes == NULL || n == 0) return ESP_ERR_INVALID_ARG;
    if (fx_slug[0] && strcmp(fx_slug, slug) != 0) return ESP_ERR_NO_MEM;   /* the ninth slug */
    if (fx_slug[0] && strcmp(fx_slug, slug) == 0) return ESP_ERR_INVALID_ARG;  /* once only */
    if (fx_brow >= 0 && (size_t)fx_brow < n) return ESP_ERR_INVALID_ARG;
    if (fx_regfail == fx_ncalls) return ESP_ERR_NO_MEM;
    snprintf(fx_slug, sizeof fx_slug, "%s", slug);
    for (size_t i = 0; i < n && fx_nreg < 32; i++)
        fx_reg[fx_nreg++] = routes[i];
    return ESP_OK;
}

/* gal3-6 item 7: the reset behind a refusal whose body will not drain. The fake counts
 * it; what the client sees is a connection reset, which no answer line can follow. */
void orb_page_os_abort(httpd_req_t *req)
{
    (void)req;
    fx_aborts++;
}

esp_err_t httpd_req_get_url_query_str(httpd_req_t *req, char *buf, size_t len)
{
    (void)req;
    /* IDF's rule, mirrored: no '?' at all answers ESP_ERR_NOT_FOUND; a buffer (or the
     * qcap knob's cap) that cannot hold the query and its NUL gets nothing and
     * ESP_ERR_HTTPD_RESULT_TRUNC; the qrc knob forces any other code item 2 wants seen. */
    if (fx_qforced) {
        const esp_err_t forced = (esp_err_t)fx_qforced;
        if (forced == ESP_ERR_NOT_FOUND && len) buf[0] = 0;
        return forced;
    }
    const size_t full = strlen(fx_query);
    if (full == 0) { if (len) buf[0] = 0; return ESP_OK; }
    if (full >= len || full > (size_t)fx_qcap) return ESP_ERR_HTTPD_RESULT_TRUNC;
    memcpy(buf, fx_query, full);
    buf[full] = 0;
    return ESP_OK;
}

esp_err_t httpd_resp_set_status(httpd_req_t *req, const char *fmt)
{ (void)req; snprintf(fx_status, sizeof fx_status, "%s", fmt); return ESP_OK; }
esp_err_t httpd_resp_set_type(httpd_req_t *req, const char *fmt)
{ (void)req; snprintf(fx_ctype, sizeof fx_ctype, "%s", fmt); return ESP_OK; }
esp_err_t httpd_resp_set_hdr(httpd_req_t *req, const char *name, const char *val)
{
    (void)req;
    if (strcmp(name, "Cache-Control") == 0) snprintf(fx_cc, sizeof fx_cc, "%s", val);
    else if (strcmp(name, "X-Content-Type-Options") == 0)
        snprintf(fx_xniff, sizeof fx_xniff, "%s", val);
    return ESP_OK;
}

static void body_add(const char *p, size_t n)
{
    if (fx_body_n + n > fx_body_cap) { fprintf(stderr, "fixture body overflow\n"); exit(2); }
    memcpy(fx_body + fx_body_n, p, n);
    fx_body_n += n;
}

esp_err_t httpd_resp_send_chunk(httpd_req_t *req, const char *buf, size_t len)
{
    (void)req;
    if (fx_depth > 0) fx_viol++;                   /* a send while the card is held (§6) */
    fx_sendn++;
    if (fx_sendfail == fx_sendn) return ESP_FAIL;
    fx_legs++;
    if (buf == NULL || len == 0) { fx_term = 1; return ESP_OK; }
    if (strlen(fx_chunks) < sizeof fx_chunks - 16)
        snprintf(fx_chunks + strlen(fx_chunks), sizeof fx_chunks - strlen(fx_chunks),
                 "%s%zu", fx_chunks[0] ? ":" : "", len);
    body_add(buf, len);
    return ESP_OK;
}

esp_err_t httpd_resp_sendstr(httpd_req_t *req, const char *str)
{
    return httpd_resp_send_chunk(req, str, str ? strlen(str) : 0);
}
"""
FX_SRC += r"""
/* ---- the card and the gate fakes; the wrapped syscalls watch the §6 rule at run time. */
void orb_sd_lock(void)   { fx_holds++; if (++fx_depth > fx_maxdepth) fx_maxdepth = fx_depth; }
void orb_sd_unlock(void) { if (--fx_depth < 0) { fx_depth = 0; fx_viol++; } }
bool orb_sd_usb_owned(void) { return fx_usb; }
/* usb-write-lock, revised: the declared-writes count; wrefuse=1 is a card that cannot
 * take a write (busy copying, or claimed to the computer) */
static int fx_wopen, fx_wpeak, fx_wrefuse, fx_wbad;
bool orb_sd_write_begin(void) { if (fx_wrefuse) return false; if (++fx_wopen > fx_wpeak) fx_wpeak = fx_wopen; return true; }
void orb_sd_write_end(void) { if (fx_wopen <= 0) fx_wbad++; else fx_wopen--; }
bool orb_sd_mounted(void) { return fx_mounted; }
esp_err_t orb_sd_ensure_mounted(void) { return (esp_err_t)fx_ensure_rc; }
bool orb_jobs_busy(void) { return fx_jobs; }
bool orb_theme_upload_busy(void) { return fx_theme; }

extern int __real_open(const char *path, int flags, ...);
extern int __real_stat(const char *path, struct stat *st);
extern int __real_fstat(int fd, struct stat *st);
extern ssize_t __real_read(int fd, void *buf, size_t n);
extern int __real_close(int fd);

static void seen(void)
{
    fx_ncard++;
    if (fx_depth == 0) fx_viol++;                  /* a card call outside a hold (§6) */
}

/* FAT's own lookup (ruling 20): the medium answers a name without regard to ASCII case, so
 * `IMG_1.JPG` reaches the file the directory holds as `img_1.jpg`, and the two spellings can
 * never stand side by side. The host's filesystem is case-sensitive, so with fat=1 the fixture
 * resolves a Photos/ name against what that directory actually holds — which is what makes a
 * route that skipped orb_photo_canon_name a case to watch (the file goes, its caches stay)
 * rather than a 404 that would let the bug pass for correct. */
static int fx_fat;
static const char *fat_name(const char *path, char *buf, size_t n);

static int fx_openrc, fx_openerr = ENOSPC;            /* -1 to refuse the temp's open */
static int fx_wshort, fx_cerc;                  /* a short write; close()'s errno */
static char fx_uf[80];                          /* unlink(): refuse names with this */
static int fx_uferr = EIO;

int __wrap_open(const char *path, int flags, ...)
{
    char sd[400];
    path = fx_sd(path, sd, sizeof sd);
    va_list ap;
    va_start(ap, flags);
    const int mode = va_arg(ap, int);
    va_end(ap);
    char al[400];
    if (fx_track) {
        fx_opens++;
        seen();
        if (fx_openrc && (flags & O_WRONLY)) { errno = fx_openerr; return fx_openrc; }
    }
    return __real_open(fat_name(path, al, sizeof al), flags, mode);
}
int __wrap_stat(const char *path, struct stat *st)
{
    char sd[400];
    path = fx_sd(path, sd, sizeof sd);
    if (fx_track) seen();
    char al[400];
    return __real_stat(fat_name(path, al, sizeof al), st);
}
int __wrap_fstat(int fd, struct stat *st)
{ if (fx_track) seen(); return __real_fstat(fd, st); }
int __wrap_close(int fd)
{
    if (fx_track) {
        seen();
        const int r = __real_close(fd);           /* the fd is really dropped */
        if (fx_cerc) { errno = fx_cerc; return -1; }
        return r;
    }
    return __real_close(fd);
}
ssize_t __wrap_read(int fd, void *buf, size_t n)
{
    if (fx_track) {
        seen();
        if (fx_readfail >= 0 && fx_rd_total >= fx_readfail) { errno = EIO; return -1; }
    }
    const ssize_t r = __real_read(fd, buf, n);
    if (fx_track && r > 0) fx_rd_total += r;
    return r;
}

/* ---- the orb_photo fakes: the served index and the caches, as scripted. */
static char fx_photos[256], fx_cachedir[256], fx_updir[256];

/* §71: the engine's claim, as scripted — granted, or a forced refusal; every window counted. */
esp_err_t orb_photo_claim(const char *slug)
{
    fx_claims++;
    snprintf(fx_claimed, sizeof fx_claimed, "%s", slug ? slug : "-");
    return (esp_err_t)fx_claimrc;
}
void orb_photo_unclaim(void) { fx_unclaims++; }
uint32_t orb_photo_gen(void) { return fx_gen; }
uint32_t orb_photo_unnamed(void) { return fx_unnamed_n; }

int orb_photo_rows(orb_photo_row_t *out, int cap)
{
    /* faithful to the worker's promise: the answer is the total, and the caller's rows are
     * min(total, cap) of them — when the scripted total exceeds the seed, the seed repeats. */
    const int total = fx_rowcount > 0 ? fx_rowcount : fx_nrows;
    const int copy = total < cap ? total : cap;
    for (int i = 0; i < copy; i++)
        out[i] = fx_rows[i < fx_nrows ? i : fx_nrows - 1];
    return total;
}

bool orb_photo_row_by_name(const char *name, orb_photo_row_t *out)
{
    for (int i = 0; i < fx_nrows; i++)
        if (strcmp(fx_rows[i].name, name) == 0) { *out = fx_rows[i]; return true; }
    return false;
}

bool orb_photo_cache_path(const char *slug, const char key[ORB_GAL_KEY_HEX + 1],
                          const char *ext, char *out, size_t outsz)
{
    char dir[ORB_PHOTO_TREE_DIR_MAX];                 /* the real builder: the asking app's tree */
    if (!orb_photo_tree_dir(dir, sizeof dir, slug, ORB_PHOTO_TREE_CACHED)) return false;
    for (int i = 0; i < ORB_GAL_KEY_HEX; i++)
        if (!isxdigit((unsigned char)key[i])) return false;
    if (key[ORB_GAL_KEY_HEX] != '\0') return false;
    if (strcmp(ext, ".disc") != 0 && strcmp(ext, ".th") != 0 &&
        strcmp(ext, ".jpg") != 0 && strcmp(ext, ".crop.jpg") != 0 &&
        strcmp(ext, ".peek") != 0) return false;
    return snprintf(out, outsz, "%s/%s%s", dir, key, ext) < (int)outsz;
}

int orb_photo_crops_load(gal_crop_ent_t **out, uint32_t wait_ms)
{
    (void)wait_ms;
    *out = NULL;
    if (fx_crops_mode < 0) return -1;
    if (fx_ncrops == 0) return 0;
    *out = malloc(sizeof **out * (size_t)fx_ncrops);
    if (!*out) return -1;
    memcpy(*out, fx_crops, sizeof **out * (size_t)fx_ncrops);
    return fx_ncrops;
}

/* ---- the write path.  The body arrives as a stream the case scripts; write(), unlink(),
 * rename() and mkdir() are wrapped so the §6 rules are watched at run time and not only by
 * grep: no card call outside a hold, and not one httpd_req_recv() inside one.  The photo
 * engine's five calls answer what the case asks and log the order they ran in. */
static char fx_in[620000];                          /* what the client "sends" */
static size_t fx_in_len, fx_in_at;
static int fx_piece = 1 << 30;                      /* the most one recv answers */
static int fx_stopat = -1;                          /* recvs after which the client hangs up */
static int fx_recvrc, fx_recvs, fx_te;               /* a recv's coded failure, TE's length */
static int fx_wrc = 1 << 30, fx_wat, fx_werr = EIO;  /* write(): code, the nth, its errno */
static int fx_writes, fx_wmax, fx_note_n;
static char fx_wfirst[16];                           /* the first bytes of the first write */
static int fx_un_n, fx_rn_n, fx_rnrc, fx_rnerr = EEXIST, fx_mk_n;
static int fx_rncalls, fx_rnat, fx_rnfrom, fx_rmrc, fx_rm_n;   /* gal8-3: rename/rmdir faults */
extern int __real_rmdir(const char *path);
static char fx_un[16][200], fx_rn[4][420];
static uint64_t fx_free = 4000000000ull;             /* orb_sd_space's free bytes */
static long long fx_now = 1000000, fx_step;          /* esp_timer_get_time, by hand */
static int fx_reqs, fx_reqrc, fx_quies, fx_qrc, fx_resumes, fx_invals, fx_css, fx_csv;
static char fx_reqname[80], fx_qname[80], fx_csname[80];
static int fx_noted;                                  /* gal8: orb_photo_note_added calls */
static char fx_notedname[96];
extern ssize_t __real_write(int fd, const void *buf, size_t n);
extern int __real_unlink(const char *path);
extern struct dirent *__real_readdir(DIR *d);
static int fx_bat;                                 /* readdir batches taken (item 6) */
extern int __real_rename(const char *from, const char *to);
extern int __real_mkdir(const char *path, mode_t mode);

/* the ASCII fold, spelled here so the fixture's two uses (the fake's row search and the
 * medium's name lookup) cannot drift apart from each other or from the shipped one */
static unsigned fx_fold(unsigned c) { return (c >= 'A' && c <= 'Z') ? c + 32u : c; }

static int fx_ieq(const char *a, const char *b)
{
    for (; *a && *b; a++, b++)
        if (fx_fold((unsigned char)*a) != fx_fold((unsigned char)*b)) return 0;
    return *a == '\0' && *b == '\0';
}

/* the path the card would answer for, or `path` itself: only a name directly in Photos/, only
 * with fat=1, only when the bytes handed match no file, and never a directory. The exact bytes
 * win when they exist, as they do on the medium. */
static const char *fat_name(const char *path, char *buf, size_t n)
{
    if (!fx_fat) return path;
    const size_t dl = strlen(fx_photos);
    if (strncmp(path, fx_photos, dl) != 0 || path[dl] != '/' || path[dl + 1] == '\0'
        || strchr(path + dl + 1, '/') != NULL)
        return path;                                   /* not one name in Photos/: no alias business */
    struct stat st;
    if (__real_stat(path, &st) == 0) return path;
    const char *out = path;
    DIR *d = opendir(fx_photos);
    if (d != NULL) {
        struct dirent *de;
        char nm[ORB_GAL_NAME_MAX];
        nm[0] = '\0';
        while ((de = __real_readdir(d)) != NULL)
            if (fx_ieq(de->d_name, path + dl + 1)) {
                snprintf(nm, sizeof nm, "%.*s", (int)sizeof nm - 1, de->d_name);
                break;
            }
        closedir(d);
        if (nm[0] && snprintf(buf, n, "%s/%s", fx_photos, nm) < (int)n) out = buf;
    }
    return out;
}

bool orb_photo_canon_name(const char *name, char out[ORB_GAL_NAME_MAX])
{
    if (out == NULL) return false;
    if (name == NULL) { out[0] = '\0'; return false; }
    int at = -1, fold = -1;
    for (int i = 0; i < fx_nrows; i++) {
        if (strcmp(fx_rows[i].name, name) == 0) { at = i; break; }
        if (fold < 0 && fx_ieq(fx_rows[i].name, name)) fold = i;
    }
    if (at < 0) at = fold;
    const bool canon = at >= 0;
    snprintf(out, ORB_GAL_NAME_MAX, "%s", canon ? fx_rows[at].name : name);
    return canon;
}

int httpd_req_get_hdr_value_len(httpd_req_t *req, const char *field)
{
    /* IDF's answer: the value's length, or 0 when the field is absent. */
    (void)req;
    return strcmp(field, "Transfer-Encoding") == 0 ? fx_te : 0;
}

static char fx_race[80];                              /* USB/MTP files this name mid-stream */
static int fx_raceat;

int httpd_req_recv(httpd_req_t *req, char *buf, size_t len)
{
    (void)req;
    fx_recvs++;
    if (fx_depth > 0) fx_viol++;                     /* recv under the card lock (§6) */
    if (fx_recvrc) return fx_recvrc;
    if (fx_stopat >= 0 && fx_recvs > fx_stopat) return -1;      /* the client hung up */
    size_t n = len;
    if (n > (size_t)fx_piece) n = (size_t)fx_piece;
    if (n > fx_in_len - fx_in_at) n = fx_in_len - fx_in_at;
    if (n == 0) return -1;
    memcpy(buf, fx_in + fx_in_at, n);
    fx_in_at += n;
    return (int)n;
}

ssize_t __wrap_write(int fd, const void *b, size_t n)
{
    if (!fx_track) return __real_write(fd, b, n);
    seen();                                          /* a card call: it must be held (§6) */
    fx_writes++;
    if ((int)n > fx_wmax) fx_wmax = (int)n;
    if (fx_writes == 1 && n >= 3)
        snprintf(fx_wfirst, sizeof fx_wfirst, "%02X%02X%02X",
                 (unsigned char)((const unsigned char *)b)[0],
                 (unsigned char)((const unsigned char *)b)[1],
                 (unsigned char)((const unsigned char *)b)[2]);
    if (fx_wat == fx_writes) errno = fx_werr;
    /* the race §7.8 names: the USB host files the target from inside the last write() */
    if (fx_raceat == fx_writes && fx_race[0]) {
        char pth[400];
        snprintf(pth, sizeof pth, "%s/%.200s", fx_photos, fx_race);
        const int rf = __real_open(pth, O_WRONLY | O_CREAT | O_TRUNC, 0666);
        if (rf >= 0) { __real_write(rf, "0123456789", 10); __real_close(rf); }
    }
    if (fx_wrc != (1 << 30)) return fx_wrc;
    if (fx_wat == fx_writes && errno) return -1;
    if (fx_wshort > 0 && (int)n > fx_wshort) {       /* FAT's answer to a full card */
        const ssize_t w = __real_write(fd, b, (size_t)fx_wshort);
        fx_logf("w%zd ", w);
        return w;
    }
    fx_logf("w%zu ", n);
    return __real_write(fd, b, n);
}

/* the name, off the path: the log stays short enough to read */
static const char *baseof(const char *p)
{
    const char *s = strrchr(p, '/');
    return s ? s + 1 : p;
}

int __wrap_unlink(const char *path)
{
    char sd[400];
    path = fx_sd(path, sd, sizeof sd);
    if (!fx_track) return __real_unlink(path);
    seen();
    if (fx_un_n < 16) snprintf(fx_un[fx_un_n++], sizeof fx_un[0], "%.190s", baseof(path));
    fx_logf("u(%s) ", baseof(path));
    if (fx_uf[0] && strstr(baseof(path), fx_uf) != NULL) {   /* the card refuses this one */
        errno = fx_uferr;
        return -1;
    }
    char al[400];
    return __real_unlink(fat_name(path, al, sizeof al));  /* FAT removes the file the alias names */
}

int __wrap_rename(const char *from, const char *to)
{
    char sf[400], st2[400];
    from = fx_sd(from, sf, sizeof sf);
    to = fx_sd(to, st2, sizeof st2);
    if (!fx_track) return __real_rename(from, to);
    seen();
    /* FAT's rename never replaces a file that stands there: the card answers EEXIST */
    errno = 0;
    fx_rncalls++;
    if (fx_rnrc) { errno = fx_rnrc; return -1; }
    if ((fx_rnat && fx_rncalls == fx_rnat) || (fx_rnfrom && fx_rncalls >= fx_rnfrom)) {
        errno = EIO;                                   /* gal8-3: the nth, or the nth on */
        return -1;
    }
    if (access(to, F_OK) == 0) { errno = fx_rnerr; return -1; }
    if (fx_rn_n < 4)
        snprintf(fx_rn[fx_rn_n++], sizeof fx_rn[0], "%s>%s", baseof(from), baseof(to));
    fx_logf("r(%s) ", baseof(to));
    return __real_rename(from, to);
}

struct dirent *__wrap_readdir(DIR *d)
{
    if (fx_track) fx_bat++;                        /* one batch read of the walk (§6) */
    return __real_readdir(d);
}

int __wrap_rmdir(const char *path)
{
    char sd[400];
    path = fx_sd(path, sd, sizeof sd);
    if (fx_track) {
        seen();
        fx_rm_n++;
        fx_logf("rd(%s) ", baseof(path));
        if (fx_rmrc) { errno = fx_rmrc; return -1; }
    }
    return __real_rmdir(path);
}

DIR *__real_opendir(const char *path);
static char fx_od[8][200];                          /* §71: every folder a route opened, as asked */
static int fx_od_n;
DIR *__wrap_opendir(const char *path)
{
    if (fx_track && fx_od_n < 8) snprintf(fx_od[fx_od_n++], sizeof fx_od[0], "%.190s", path);
    char sd[400];
    return __real_opendir(fx_sd(path, sd, sizeof sd));
}

int __wrap_mkdir(const char *path, mode_t mode)
{
    char sd[400];
    path = fx_sd(path, sd, sizeof sd);
    if (fx_track) { seen(); fx_mk_n++; }              /* the fixture's setup is not the handler's */
    return mkdirat(AT_FDCWD, path, mode);             /* not mkdir(): that is the wrapped name */
}

void orb_sd_space(uint64_t *out_total, uint64_t *out_free)
{
    if (out_total) *out_total = 8000000000ull;
    if (out_free) *out_free = fx_free;
}
void orb_sd_note_write(void) { fx_note_n++; }        /* the worker's idle gate, metered */
int64_t esp_timer_get_time(void)
{
    const long long v = fx_now;
    fx_now += fx_step;
    return v;
}

void orb_photo_ensure_dirs(const char *slug)
{
    char d[ORB_PHOTO_TREE_DIR_MAX];
    orb_sd_lock();
    mkdir(ORB_PHOTO_TREE_BASE, 0777);
    for (int part = 0; part < 3; part++)
        if (orb_photo_tree_dir(d, sizeof d, slug, (orb_photo_tree_part_t)part)) mkdir(d, 0777);
    orb_sd_unlock();
}

esp_err_t orb_photo_request(const char *name)
{
    if (fx_depth > 0) fx_viol++;                     /* the queue takes the card's own locks */
    fx_reqs++;
    snprintf(fx_reqname, sizeof fx_reqname, "%.70s", name ? name : "");
    fx_logf("req(%s) ", baseof(fx_reqname));
    return (esp_err_t)fx_reqrc;
}
bool orb_photo_note_added(const char *name, uint32_t size)
{
    if (fx_depth > 0) fx_viol++;                     /* the index lock, never under the card's */
    fx_noted++;
    snprintf(fx_notedname, sizeof fx_notedname, "%.70s %u", name ? name : "", (unsigned)size);
    return true;
}
esp_err_t orb_photo_quiesce(const char *name, uint32_t wait_ms)
{
    if (fx_depth > 0) fx_viol++;
    fx_quies++;
    snprintf(fx_qname, sizeof fx_qname, "%.70s", name ? name : "");
    fx_logf("q(%s,%u) ", name ? baseof(fx_qname) : "*", wait_ms);
    return (esp_err_t)fx_qrc;
}
void orb_photo_resume(void)
{
    if (fx_depth > 0) fx_viol++;
    fx_resumes++;
    fx_logf("rs ");
}
void orb_photo_invalidate(void)
{
    if (fx_depth > 0) fx_viol++;
    fx_invals++;
    fx_logf("iv ");
}
esp_err_t orb_photo_crop_save(const char *name, const gal_crop_t *crop, uint32_t wait_ms)
{
    if (fx_depth > 0) fx_viol++;
    fx_css++;
    snprintf(fx_csname, sizeof fx_csname, "%.70s", name ? name : "");
    fx_logf("cs(%s%s,%u) ", baseof(fx_csname), crop ? "" : ":null", wait_ms);
    return (esp_err_t)fx_csv;
}

/* ---- gal8-3: the album routes' two engine seams, recorded. index_edit is the walk's end
 * state (host_photo_test.py pins gal_index_edit itself); crops_carry is crops.json's row going
 * with its photo. Each logs its call with the op and the two names, and answers what the case
 * scripts: ierc for the edit, ccrc for every carry, ccat for the nth carry alone. */
static int fx_ie, fx_ierc, fx_ccn, fx_ccrc, fx_ccat;
static char fx_ielast[160], fx_cclast[160];
esp_err_t orb_photo_index_edit(int op, const char *a, const char *b)
{
    if (fx_depth > 0) fx_viol++;
    fx_ie++;
    snprintf(fx_ielast, sizeof fx_ielast, "%d|%.60s|%.60s", op, a ? a : "-", b ? b : "-");
    fx_logf("ie(%s) ", fx_ielast);
    return (esp_err_t)fx_ierc;
}
esp_err_t orb_photo_crops_carry(int op, const char *from, const char *to, uint32_t wait_ms)
{
    if (fx_depth > 0) fx_viol++;
    fx_ccn++;
    snprintf(fx_cclast, sizeof fx_cclast, "%d|%.60s|%.60s", op, from ? from : "-", to ? to : "-");
    fx_logf("cc(%s,%u) ", fx_cclast, wait_ms);
    if (fx_ccat && fx_ccn == fx_ccat) return ESP_FAIL;
    return (esp_err_t)fx_ccrc;
}

/* ---- gal7-4's fake world: a store holding the manifest the gallery ships, an album
 * table in the shape gal7-2's engine answers, and STRONG versions of the two seams
 * orb_photo_http.c defines weak — the walk's folder tallies and the armed deadline.
 * cfg_set mirrors orb_svc.c's door: the declared range is the store's, the default is
 * the manifest's (a key never written reads back its def, first-run included), and a
 * landing moves the generation. Every accepted write is recorded, so a refusal's dump
 * answers ncfg=0 and a written key is an observed fact in cfgw= and not a claim. */
static orb_setting_desc_t fx_desc[] = {
    { "interval", ORB_SET_ENUM,   0, 4,  2, "" },
    { "order",    ORB_SET_ENUM,   0, 1,  0, "" },
    { "paused",   ORB_SET_TOGGLE, 0, 1,  0, "" },
    { "trans",    ORB_SET_ENUM,   0, 4,  1, "" },
    { "trans_ms", ORB_SET_ENUM,   0, 3,  1, "" },
    { "album",    ORB_SET_INT,    0, 15, 0, "" },
};
#define FX_NCFG 6
static orb_app_t fx_app;
static int32_t fx_store[FX_NCFG];           /* -1: no key yet, the manifest's def answers */
static int fx_appoff, fx_cfgfail;           /* no gallery row; the store says NO_MEM */
static char fx_cfgw[8][40]; static int fx_ncfg;
static int fx_ready = 0, fx_nextms = -1;
static uint32_t fx_tbad, fx_tmore;

static esp_err_t fx_cfg_get(orb_app_t *a, const char *id, int32_t *out)
{
    (void)a;
    for (int i = 0; i < FX_NCFG; i++)
        if (!strcmp(id, fx_desc[i].id)) {
            *out = fx_store[i] < 0 ? fx_desc[i].def : fx_store[i];
            return ESP_OK;
        }
    return ESP_ERR_NOT_FOUND;
}
static esp_err_t fx_cfg_set(orb_app_t *a, const char *id, int32_t v)
{
    (void)a;
    for (int i = 0; i < FX_NCFG; i++)
        if (!strcmp(id, fx_desc[i].id)) {
            if (v < fx_desc[i].min || v > fx_desc[i].max) return ESP_ERR_INVALID_ARG;
            if (fx_cfgfail) return ESP_ERR_NO_MEM;
            if (fx_ncfg < 8) snprintf(fx_cfgw[fx_ncfg], sizeof fx_cfgw[0], "%s=%d", id, (int)v);
            fx_ncfg++;
            fx_store[i] = v;
            return ESP_OK;
        }
    return ESP_ERR_NOT_FOUND;
}
static orb_svc_t fx_svc;
const orb_svc_t *orb_svc_table(void) { return &fx_svc; }
const orb_app_t *orb_app_find_slug(const char *slug)
{
    return (!fx_appoff && slug && !strcmp(slug, "album_app")) ? &fx_app : NULL;
}
int orb_app_index_of(const orb_app_t *a) { (void)a; return 7; }
static int fx_ready_slot = -99;                       /* gal8: the slot the route asked about */
int32_t orb_photos_ready(int slot) { fx_ready_slot = slot; return fx_ready; }

/* the album table: root first, folders in name order, index 0's name the empty string
 * the engine really answers. albrc scripts the sentinel count() and name() answer. */
static char fx_anm[16][ORB_GAL_NAME_MAX];
static int32_t fx_acnt[16];
static int fx_nalb;
static int32_t fx_albrc;
int32_t orb_photo_album_count(void) { return fx_albrc ? fx_albrc : fx_nalb; }
int32_t orb_photo_album_name(int32_t i, char *buf, int32_t cap)
{
    if (fx_albrc) return fx_albrc;
    if (i < 0 || i >= fx_nalb) return ORB_PHOTO_ALB_NO_ALBUM;
    snprintf(buf, cap, "%s", fx_anm[i]);
    return (int32_t)strlen(fx_anm[i]);
}
int32_t orb_photo_album_photos(int32_t i)
{
    if (fx_albrc) return fx_albrc;
    if (i < 0 || i >= fx_nalb) return ORB_PHOTO_ALB_NO_ALBUM;
    return fx_acnt[i];
}
/* the strong seams: what the walk found, and what the slideshow has armed. */
void orb_photo_walk_tallies(uint32_t *bad, uint32_t *more)
{
    if (bad) *bad = fx_tbad;
    if (more) *more = fx_tmore;
}
int32_t orb_photo_next_in_ms(void) { return fx_nextms; }

/* ---- the protocol */
/* every reset made a fresh tree under /tmp and none was ever removed: 120k of them filled the
 * volume's inodes (gal8-3). The tree a reset or a quit leaves behind is removed here. */
static void fx_root_drop(void)
{
    if (strstr(fx_root, "/fxgal") == NULL) return;    /* only a tree this fixture made */
    char cmd[300];
    snprintf(cmd, sizeof cmd, "rm -rf '%s'", fx_root);
    if (system(cmd) != 0) fprintf(stderr, "fixture: could not remove %s\n", fx_root);
    fx_root[0] = 0;
}

static void reset_all(void)
{
    fx_nrows = fx_ncrops = fx_crops_mode = fx_rowcount = 0;
    fx_query[0] = 0; fx_qcap = 4096; fx_gen = 7; fx_unnamed_n = 0;
    fx_wopen = fx_wpeak = fx_wrefuse = fx_wbad = 0;
    fx_usb = 0; fx_mounted = 1; fx_ensure_rc = 0; fx_jobs = 0; fx_theme = 0; fx_nomem = 0;
    fx_fat = 0;
    fx_readfail = -1; fx_sendfail = 0;
    fx_req.content_len = 0;
    fx_in_len = fx_in_at = 0;
    fx_piece = 1 << 30; fx_stopat = -1; fx_recvrc = 0; fx_te = 0;
    fx_wrc = 1 << 30; fx_wat = 0; fx_werr = EIO;
    fx_wshort = 0; fx_cerc = 0; fx_uf[0] = 0; fx_uferr = EIO;
    fx_qforced = 0; fx_sealed = 0; fx_brow = -1; fx_aborts = 0;
    fx_rnrc = 0; fx_rnerr = EEXIST;
    fx_rnat = fx_rnfrom = fx_rmrc = 0;
    fx_ierc = fx_ccrc = fx_ccat = 0;
    fx_race[0] = 0; fx_raceat = 0;
    fx_openrc = 0; fx_openerr = ENOSPC;
    fx_reqrc = fx_qrc = fx_csv = 0;
    for (int i = 0; i < FX_NCFG; i++) fx_store[i] = -1;   /* first run: the manifest's def */
    fx_app = (orb_app_t){0};
    fx_app.flash_slot = 5;                            /* gal8: distinct from orb_app_index_of's 7 */
    fx_app.slug = "album_app";                        /* §71: the fixture's photo app */
    fx_app.title = "Gallery";                         /* its title names the root album */
    snprintf(fx_rslug, sizeof fx_rslug, "album_app");
    fx_rslug_null = 0; fx_cap = -1; fx_claims = fx_unclaims = fx_claimrc = 0; fx_claimed[0] = 0;
    fx_ready_slot = -99;
    fx_app.settings = fx_desc; fx_app.n_settings = FX_NCFG;
    memset(&fx_svc, 0, sizeof fx_svc);
    fx_svc.cfg_get = fx_cfg_get; fx_svc.cfg_set = fx_cfg_set;
    fx_appoff = fx_cfgfail = fx_ncfg = 0; fx_cfgw[0][0] = 0;
    fx_nalb = 0; fx_albrc = 0; fx_ready = 0; fx_nextms = -1;
    fx_tbad = fx_tmore = 0;
    fx_free = 4000000000ull; fx_now = 1000000; fx_step = 0;
    fx_logn = 0; fx_logbuf[0] = 0;
    fx_nreg = fx_ncalls = fx_regfail = 0; fx_slug[0] = 0;
    fx_root_drop();                   /* gal8-3: the last boot's tree goes; /tmp is not a heap */
    snprintf(fx_root, sizeof fx_root, "%s", getenv("TMPDIR") ? getenv("TMPDIR") : "/tmp");
    strncat(fx_root, "/fxgalXXXXXX", sizeof fx_root - 1);
    if (!mkdtemp(fx_root)) { perror("mkdtemp"); exit(2); }
    snprintf(fx_photos, sizeof fx_photos, "%s/images/album_app", fx_root);
    snprintf(fx_cachedir, sizeof fx_cachedir, "%s/images/album_app/.cache", fx_root);
    snprintf(fx_updir, sizeof fx_updir, "%s/images/album_app/.up", fx_root);
    char cmd[1100];
    snprintf(cmd, sizeof cmd, "mkdir -p '%s' '%s' '%s'", fx_photos, fx_cachedir, fx_updir);
    if (system(cmd) != 0) exit(2);
    fx_body = xmalloc(fx_body_cap);
    (void)orb_photo_http_init();      /* the boot this fixture stands for (gal3-6) */
}

static void seed_file(const char *rel, long size)   /* deterministic pattern bytes */
{
    char path[400];
    snprintf(path, sizeof path, "%s/%s", fx_root, rel);
    char *slash = strrchr(path, '/');
    if (slash) { *slash = 0; mkdir(path, 0777); *slash = '/'; }
    const int fd = __real_open(path, O_WRONLY | O_CREAT | O_TRUNC, 0666);
    if (fd < 0) { perror(path); exit(2); }
    for (long i = 0; i < size; i++) {
        const char b = (char)(unsigned char)(i * 7 + 3);
        if (write(fd, &b, 1) != 1) exit(2);
    }
    close(fd);
}

static void call_now(const char *method, const char *uri)
{
    /* the gate's own door: /api/v1/apps/<slug>/<path>, the route app's own slug (§71) */
    const orb_page_route_t *hit = NULL;
    const httpd_method_t want = strcmp(method, "POST") == 0 ? HTTP_POST : HTTP_GET;
    for (int i = 0; i < fx_nreg; i++) {
        char full[80];
        snprintf(full, sizeof full, "/api/v1/apps/%s/%s", fx_rslug, fx_reg[i].path);
        if (fx_reg[i].method == want && strcmp(full, uri) == 0) hit = &fx_reg[i];
    }
    if (!hit) { printf("resp found=0\n"); fflush(stdout); return; }
    fx_depth = fx_maxdepth = fx_viol = fx_holds = fx_opens = fx_ncard = 0;
    fx_rd_total = 0; fx_sendn = 0; fx_aborts = 0; fx_pagecards = 0;
    fx_recvs = fx_writes = fx_wmax = fx_note_n = 0;
    fx_un_n = fx_rn_n = fx_mk_n = fx_bat = 0;
    fx_claims = fx_unclaims = fx_foreign = fx_od_n = 0; fx_foreign_last[0] = 0;
    fx_reqs = fx_quies = fx_resumes = fx_invals = fx_css = 0;
    fx_noted = 0;
    fx_notedname[0] = 0;
    fx_ie = fx_ccn = fx_rncalls = fx_rm_n = 0; fx_ielast[0] = fx_cclast[0] = 0;
    fx_in_at = 0; fx_wfirst[0] = 0;
    fx_ncfg = 0; fx_cfgw[0][0] = 0;                    /* the writes of THIS call, §4's witness */
    fx_logn = 0; fx_logbuf[0] = 0;
    fx_status[0] = fx_ctype[0] = fx_cc[0] = fx_xniff[0] = 0;
    fx_body_n = 0; fx_legs = 0; fx_term = 0; fx_chunks[0] = 0;
    snprintf(fx_status, sizeof fx_status, "%s", "200 OK");   /* httpd's default until moved */
    fx_track = 1;
    const esp_err_t rc = hit->handler(&fx_req);
    fx_track = 0;
    if (fx_depth != 0) fx_viol++;                  /* a hold the handler never dropped */
    fx_body[fx_body_n] = 0;
    printf("resp found=1 rc=%d legs=%d term=%d viol=%d depth=%d maxdepth=%d holds=%d "
           "opens=%d ncard=%d pagecards=%d nrecv=%d nwrite=%d wmax=%d note=%d nunlink=%d nrename=%d "
           "nmkdir=%d req=%d quies=%d resume=%d inval=%d cs=%d nabort=%d nbatch=%d "
           "wopen=%d wpeak=%d wbad=%d ncfg=%d ie=%d ncarry=%d nrmdir=%d chunks=",
           (int)rc, fx_legs, fx_term, fx_viol, fx_depth, fx_maxdepth, fx_holds, fx_opens,
           fx_ncard, fx_pagecards, fx_recvs, fx_writes, fx_wmax, fx_note_n, fx_un_n, fx_rn_n, fx_mk_n,
           fx_reqs, fx_quies, fx_resumes, fx_invals, fx_css, fx_aborts, fx_bat,
           fx_wopen, fx_wpeak, fx_wbad, fx_ncfg, fx_ie, fx_ccn, fx_rm_n);
    pct_put("ielast", fx_ielast);
    printf(" noted=%d rslot=%d claims=%d unclaims=%d foreign=%d", fx_noted, fx_ready_slot,
           fx_claims, fx_unclaims, fx_foreign);
    pct_put("foreignlast", fx_foreign_last);
    pct_put("claimed", fx_claimed);
    pct_put("notedname", fx_notedname);
    pct_put("cclast", fx_cclast);
    pct_put("status", fx_status);
    pct_put("ctype", fx_ctype);
    pct_put("cc", fx_cc);
    pct_put("xniff", fx_xniff);
    pct_put("chunks", fx_chunks);
    pct_putn("body", fx_body, fx_body_n);
    pct_put("log", fx_logbuf);
    pct_put("whead", fx_wfirst);
    char cfglist[8 * 44] = "";
    for (int i = 0; i < fx_ncfg && i < 8; i++)
        snprintf(cfglist + strlen(cfglist), sizeof cfglist - strlen(cfglist), "%s%s",
                 i ? "," : "", fx_cfgw[i]);
    pct_put("cfgw", cfglist);
    char unlist[16 * 202] = "", rnlist[4 * 422] = "";
    for (int i = 0; i < fx_un_n; i++)
        snprintf(unlist + strlen(unlist), sizeof unlist - strlen(unlist), "%s%s",
                 i ? "," : "", fx_un[i]);
    for (int i = 0; i < fx_rn_n; i++)
        snprintf(rnlist + strlen(rnlist), sizeof rnlist - strlen(rnlist), "%s%s",
                 i ? "," : "", fx_rn[i]);
    pct_put("un", unlist);
    pct_put("rn", rnlist);
    pct_put("reqname", fx_reqname);
    pct_put("qname", fx_qname);
    pct_put("csname", fx_csname);
    printf("\n");
    fflush(stdout);
}

int main(void)
{
    setvbuf(stdout, NULL, _IOLBF, 0);
    reset_all();
    char line[8192];
    while (fgets(line, sizeof line, stdin)) {
        char *nl = strchr(line, '\n');
        if (nl) *nl = 0;
        char *save = NULL;
        char *cmd = strtok_r(line, " ", &save);
        if (!cmd) continue;
        if (strcmp(cmd, "quit") == 0) { free(fx_body); fx_body = NULL; fx_root_drop(); break; }
        char *a1 = strtok_r(NULL, " ", &save);
        if (strcmp(cmd, "reset") == 0) { free(fx_body); reset_all();
            printf("ok regs=%d slug=%s cap=%d\n", fx_nreg, fx_slug[0] ? fx_slug : "-", fx_cap); }
        else if (strcmp(cmd, "row") == 0) {
            pct_dec(a1);
            orb_photo_row_t *r = &fx_rows[fx_nrows];
            memset(r, 0, sizeof *r);
            snprintf(r->name, sizeof r->name, "%s", a1);
            r->size = (uint32_t)atol(strtok_r(NULL, " ", &save));
            r->status = (uint8_t)atoi(strtok_r(NULL, " ", &save));
            r->reason = (uint8_t)atoi(strtok_r(NULL, " ", &save));
            r->fails = (uint8_t)atoi(strtok_r(NULL, " ", &save));
            gal_key(r->name, r->size, r->key);
            fx_nrows++;
            printf("ok %s\n", r->key);
        } else if (strcmp(cmd, "alb") == 0) {
            /* alb <name|-> <count>: one row of the album table, in the order given —
             * the engine's own shape is root first, folders in name order. "-" is the
             * root: the empty name orb_photo_album_name really answers for index 0. */
            char *nm = a1, *ct = strtok_r(NULL, " ", &save);
            if (nm && ct && fx_nalb < 16) {
                snprintf(fx_anm[fx_nalb], sizeof fx_anm[0], "%s", nm);
                if (!strcmp(fx_anm[fx_nalb], "-")) fx_anm[fx_nalb][0] = 0;
                else pct_dec(fx_anm[fx_nalb]);
                fx_acnt[fx_nalb] = atol(ct);
                printf("ok %d\n", fx_nalb++);
            } else printf("ok -1\n");
        } else if (strcmp(cmd, "setv") == 0) {
            /* setv <key> <v>: script the store directly, the way an app's own write would:
             * the route reads the same fake the POST writes through. */
            char *kk = a1, *vv = strtok_r(NULL, " ", &save);
            int i = 0;
            while (i < FX_NCFG && strcmp(kk ? kk : "", fx_desc[i].id)) i++;
            if (i < FX_NCFG && vv) { fx_store[i] = (int32_t)atol(vv); printf("ok\n"); }
            else printf("ok?\n");
        } else if (strcmp(cmd, "crops") == 0) {
            fx_crops_mode = atoi(a1);
            printf("ok\n");
        } else if (strcmp(cmd, "crop") == 0) {
            pct_dec(a1);
            gal_crop_ent_t *e = &fx_crops[fx_ncrops++];
            memset(e, 0, sizeof *e);
            snprintf(e->name, sizeof e->name, "%s", a1);
            e->crop.size = (uint32_t)atol(strtok_r(NULL, " ", &save));
            e->crop.cx = (float)atof(strtok_r(NULL, " ", &save));
            e->crop.cy = (float)atof(strtok_r(NULL, " ", &save));
            e->crop.zoom = (float)atof(strtok_r(NULL, " ", &save));
            e->crop.rot = atoi(strtok_r(NULL, " ", &save));
            printf("ok\n");
        } else if (strcmp(cmd, "file") == 0) {
            pct_dec(a1);
            seed_file(a1, atol(strtok_r(NULL, " ", &save)));
            printf("ok\n");
        } else if (strcmp(cmd, "key") == 0) {
            pct_dec(a1);
            char k[ORB_GAL_KEY_HEX + 1];
            gal_key(a1, (uint32_t)atol(strtok_r(NULL, " ", &save)), k);
            printf("key %s\n", k);
        } else if (strcmp(cmd, "knob") == 0 || strcmp(cmd, "inj") == 0) {
            char *tok = a1;
            while (tok) {
                char *kv = tok;
                tok = strtok_r(NULL, " ", &save);
                char *eq = strchr(kv, '=');
                if (!eq) continue;
                *eq = 0;
                if (!strcmp(kv, "uf")) {                       /* a name, not a number */
                    snprintf(fx_uf, sizeof fx_uf, "%.70s", eq + 1);
                    continue;
                }
                if (!strcmp(kv, "rslug")) {                    /* §71: the route's app; - is NULL */
                    fx_rslug_null = strcmp(eq + 1, "-") == 0;
                    if (!fx_rslug_null) snprintf(fx_rslug, sizeof fx_rslug, "%.30s", eq + 1);
                    continue;
                }
                if (!strcmp(kv, "title")) {                    /* §71: the app's title; - is empty */
                    static char t[40];
                    snprintf(t, sizeof t, "%.38s", strcmp(eq + 1, "-") == 0 ? "" : eq + 1);
                    fx_app.title = t;
                    continue;
                }
                const long v = atol(eq + 1);
                if (!strcmp(kv, "usb")) fx_usb = (int)v;
                if (!strcmp(kv, "wrefuse")) fx_wrefuse = (int)v;
                else if (!strcmp(kv, "mounted")) fx_mounted = (int)v;
                else if (!strcmp(kv, "ensure")) fx_ensure_rc = (int)v;
                else if (!strcmp(kv, "jobs")) fx_jobs = (int)v;
                else if (!strcmp(kv, "theme")) fx_theme = (int)v;
                else if (!strcmp(kv, "nomem")) fx_nomem = (int)v;
                else if (!strcmp(kv, "qcap")) fx_qcap = (int)v;
                else if (!strcmp(kv, "gen")) fx_gen = (uint32_t)v;
                else if (!strcmp(kv, "unnamed")) fx_unnamed_n = (uint32_t)v;
                else if (!strcmp(kv, "rowcount")) fx_rowcount = (int)v;
                else if (!strcmp(kv, "readfail")) fx_readfail = v;
                else if (!strcmp(kv, "sendfail")) fx_sendfail = (int)v;
                else if (!strcmp(kv, "clen")) fx_req.content_len = (size_t)v;
                else if (!strcmp(kv, "te")) fx_te = (int)v;
                else if (!strcmp(kv, "claimrc")) fx_claimrc = (int)v;
                else if (!strcmp(kv, "piece")) fx_piece = (int)v;
                else if (!strcmp(kv, "stopat")) fx_stopat = (int)v;
                else if (!strcmp(kv, "recvrc")) fx_recvrc = (int)v;
                else if (!strcmp(kv, "wrc")) fx_wrc = (int)v;
                else if (!strcmp(kv, "wshort")) fx_wshort = (int)v;
                else if (!strcmp(kv, "cerc")) fx_cerc = (int)v;
                else if (!strcmp(kv, "uferr")) fx_uferr = (int)v;
                else if (!strcmp(kv, "qerr")) fx_qforced = (int)v;
                else if (!strcmp(kv, "sealed")) fx_sealed = (int)v;
                else if (!strcmp(kv, "brow")) fx_brow = (int)v;
                else if (!strcmp(kv, "wat")) fx_wat = (int)v;
                else if (!strcmp(kv, "werr")) fx_werr = (int)v;
                else if (!strcmp(kv, "rnrc")) fx_rnrc = (int)v;
                else if (!strcmp(kv, "rnerr")) fx_rnerr = (int)v;
                else if (!strcmp(kv, "raceat")) fx_raceat = (int)v;
                else if (!strcmp(kv, "openrc")) fx_openrc = (int)v;
                else if (!strcmp(kv, "openerr")) fx_openerr = (int)v;
                else if (!strcmp(kv, "free")) fx_free = (uint64_t)v;
                else if (!strcmp(kv, "now")) fx_now = v;
                else if (!strcmp(kv, "step")) fx_step = v;
                else if (!strcmp(kv, "reqrc")) fx_reqrc = (int)v;
                else if (!strcmp(kv, "qrc")) fx_qrc = (int)v;
                else if (!strcmp(kv, "csv")) fx_csv = (int)v;
                else if (!strcmp(kv, "fat")) fx_fat = (int)v;
                else if (!strcmp(kv, "tbad")) fx_tbad = (uint32_t)v;
                else if (!strcmp(kv, "tmore")) fx_tmore = (uint32_t)v;
                else if (!strcmp(kv, "nextms")) fx_nextms = (int)v;
                else if (!strcmp(kv, "ready")) fx_ready = (int)v;
                else if (!strcmp(kv, "albrc")) fx_albrc = (int)v;
                else if (!strcmp(kv, "cfgfail")) fx_cfgfail = (int)v;
                else if (!strcmp(kv, "appoff")) fx_appoff = (int)v;
                else if (!strcmp(kv, "rnat")) fx_rnat = (int)v;
                else if (!strcmp(kv, "rnfrom")) fx_rnfrom = (int)v;
                else if (!strcmp(kv, "rmrc")) fx_rmrc = (int)v;
                else if (!strcmp(kv, "ierc")) fx_ierc = (int)v;
                else if (!strcmp(kv, "ccrc")) fx_ccrc = (int)v;
                else if (!strcmp(kv, "ccat")) fx_ccat = (int)v;
            }
            printf("ok\n");
        } else if (strcmp(cmd, "body") == 0) {
            snprintf(fx_in, sizeof fx_in, "%.610000s", a1 ? a1 : "");
            fx_in_len = (size_t)pct_dec(fx_in);
            fx_in_at = 0;
            printf("ok %zu\n", fx_in_len);
        } else if (strcmp(cmd, "jpeg") == 0) {
            long n = a1 ? atol(a1) : 0;                       /* a JPEG-shaped body of n bytes */
            if (n > (long)sizeof fx_in) n = (long)sizeof fx_in;
            if (n > 0) fx_in[0] = (char)0xFF;
            if (n > 1) fx_in[1] = (char)0xD8;
            if (n > 2) fx_in[2] = (char)0xFF;
            for (long i = 3; i < n; i++) fx_in[i] = (char)(unsigned char)(i * 11 + 5);
            fx_in_len = (size_t)n;
            fx_in_at = 0;
            printf("ok %ld\n", n);
        } else if (strcmp(cmd, "root") == 0) {
            printf("root %s\n", fx_root);
        } else if (strcmp(cmd, "rmdir") == 0) {
            char path[400];
            pct_dec(a1);
            snprintf(path, sizeof path, "%s/%s", fx_root, a1);
            printf("ok %d\n", rmdir(path) == 0);
        } else if (strcmp(cmd, "mkd") == 0) {              /* gal8-3: an (empty) folder */
            char path[400];
            pct_dec(a1);
            snprintf(path, sizeof path, "%s/%s", fx_root, a1);
            printf("ok %d\n", mkdirat(AT_FDCWD, path, 0777) == 0);
        } else if (strcmp(cmd, "race") == 0) {
            snprintf(fx_race, sizeof fx_race, "%.70s", a1 ? a1 : "");
            pct_dec(fx_race);
            printf("ok\n");
        } else if (strcmp(cmd, "call") == 0) {
            char *uri = strtok_r(NULL, " ", &save), *q = strtok_r(NULL, " ", &save);
            fx_query[0] = 0;
            if (q && strcmp(q, "-")) { snprintf(fx_query, sizeof fx_query, "%s", q); pct_dec(fx_query); }
            pct_dec(uri);
            call_now(a1, uri);
        } else if (strcmp(cmd, "rereg") == 0) {
            /* `rereg -` calls init again without a boot: a slug registers once, so the
             * registry must refuse it whole. `rereg again` clears the table first, the
             * way a reboot clears the registry before the boot ladder runs. */
            fx_logn = 0; fx_logbuf[0] = 0;
            if (a1 && strcmp(a1, "again") == 0) { fx_nreg = 0; fx_slug[0] = 0; fx_cap = -1; }
            const esp_err_t rc = orb_photo_http_init();
            printf("regrc=%d nreg=%d calls=%d", (int)rc, fx_nreg, fx_ncalls);
            pct_put("slug", fx_slug);
            pct_put("log", fx_logbuf);
            printf("\n");
        } else {
            printf("? unknown command %s\n", cmd);
        }
        fflush(stdout);
    }
    fx_root_drop();                   /* stdin closed without a quit: the last tree goes too */
    return 0;
}
"""


class FxD:
    """the part 2 driver: one child, one line protocol; answers parsed to a dict."""

    def __init__(self, exe):
        self.d = Driver(exe)
        r = self.d.ask("reset")
        self.reg = int(r.split("regs=")[1].split()[0])
        w = r.split("slug=")[1].split() if "slug=" in r else []
        self.slug = w[0] if w else ""
        self.cap = int(r.split("cap=")[1].split()[0]) if "cap=" in r else -1

    def ask(self, line):
        return self.d.ask(line)

    def reset(self):
        r = self.d.ask("reset")
        self.reg = int(r.split("regs=")[1].split()[0])
        w = r.split("slug=")[1].split() if "slug=" in r else []
        self.slug = w[0] if w else ""
        self.cap = int(r.split("cap=")[1].split()[0]) if "cap=" in r else -1
        return self.reg

    def knob(self, spec):
        self.d.ask("knob " + spec)

    def row(self, name, size, status=1, reason=0, fails=0):
        return self.ask("row %s %d %d %d %d" % (pe(name), size, status, reason,
                                                fails)).split()[1]

    def crop(self, name, size, cx, cy, zoom, rot):
        self.ask("crop %s %d %s %s %s %d" % (pe(name), size, cx, cy, zoom, rot))

    def crops(self, mode):
        self.ask("crops %d" % mode)

    def alb(self, name, count):
        """one album-table row, in order; name "" is the root (the engine's empty name,
        the word Gallery is this step's route's to spell)."""
        return self.ask("alb %s %d" % ("-" if not name else pe(name), count)).split()[1]

    def setv(self, key, v):
        """a stored value without a door: what an app's own write would have left."""
        return self.ask("setv %s %d" % (key, v))

    def file(self, rel, size):
        self.ask("file %s %d" % (pe(rel), size))

    def key(self, name, size):
        return self.ask("key %s %d" % (pe(name), size)).split()[1]

    def call(self, uri, query="", method="GET"):
        raw = self.ask("call %s %s %s" % (method, pe(uri), pe(query) if query else "-"))
        EXTRA["line"] = raw[:400]
        return pars(raw)

    def body(self, data):
        """the bytes the client "sends", as a stream the fake recv hands out in pieces."""
        raw = self.d.ask("body %s" % pe(data))
        EXTRA["line"] = raw[:200]
        return raw

    def root(self):
        return self.d.ask("root").split()[1]

    def mkd(self, rel):
        return self.d.ask("mkd %s" % pe(rel))

    def rmdir(self, rel):
        return self.d.ask("rmdir %s" % pe(rel))

    def exists(self, rel):
        return os.path.exists(os.path.join(self.root(), rel))

    def read(self, rel):
        with open(os.path.join(self.root(), rel), "rb") as fh:
            return fh.read()

    def jbytes(self, n):
        """what the driver's `jpeg n` stream holds: FF D8 FF, then a fill the case can read"""
        return b"\xff\xd8\xff"[:n] + bytes([(i * 11 + 5) & 0xFF for i in range(3, n)])

    def race(self, name, at):
        """the USB host files `name` in Photos/ while recv number `at` runs"""
        """the USB host files `name` in Photos/ while recv number `at` runs"""
        self.d.ask("race %s" % pe(name))
        self.d.ask("knob raceat=%d" % at)

    def jpeg(self, n):
        raw = self.d.ask("jpeg %d" % n)               # a body that starts FF D8 FF, n bytes
        EXTRA["line"] = raw[:200]
        return raw

    def rereg(self, again=0):
        raw = self.ask("rereg %s" % ("again" if again else "-"))
        EXTRA["line"] = raw[:400]
        return pars(raw)

    def close(self):
        self.d.close()


URIS = {"list": "/api/v1/apps/album_app/list", "preview": "/api/v1/apps/album_app/preview",
        "thumb": "/api/v1/apps/album_app/thumb",
        "cropjpg": "/api/v1/apps/album_app/cropjpg", "orig": "/api/v1/apps/album_app/orig",
        "add": "/api/v1/apps/album_app/add", "crop": "/api/v1/apps/album_app/crop",
        "delete": "/api/v1/apps/album_app/delete",
        "delete-all": "/api/v1/apps/album_app/delete-all",
        "state": "/api/v1/apps/album_app/state",
        "settings": "/api/v1/apps/album_app/settings"}
GET_URIS = [URIS[k] for k in ("list", "preview", "thumb", "cropjpg", "orig", "state")]
POST_URIS = [URIS[k] for k in ("add", "crop", "delete", "delete-all", "settings")]


def pat(n):
    """the bytes seed_file writes: the driver and this file agree on them."""
    return bytes((i * 7 + 3) & 0xFF for i in range(n))


def pars(s):
    return dict(t.split("=", 1) for t in s.split(" ") if "=" in t)


def ck_httpx(f):
    """§6 through the fixture: the registration, then the list."""
    check(f.reg == 17 and f.cap == 12 and f.slug == "-",
          "§71.4: init puts the seventeen rows up for the photos permission (12) and under no "
          "slug (got %d/%s/%d)" % (f.reg, f.slug, f.cap))
    r = f.rereg(0)                                   # init again, no boot between
    check(r.get("regrc") == "258" and r.get("nreg") == "17" and int(r.get("calls", "9")) == 2,
          "a second init is refused the whole table — a permission registers once (§71.4)")
    log = pd(r.get("log", ""))
    check(b"photo routes add" in log,
          "the failure is logged by orb_photo_http_init, naming the table")
    f.reset()
    f.knob("brow=3")                                 # one bad row in the table
    r = f.rereg(1)                                   # `again`: the registry is fresh
    check(r.get("regrc") == "258" and r.get("nreg") == "0",
          "one bad row refuses the whole table: no half of it goes up (§3.4)")
    f.knob("brow=-1 sealed=1")                       # the seal fell without the gallery on it
    r = f.rereg(1)                                   # `again`: the table cleared first
    check(r.get("regrc") == "259" and r.get("nreg") == "0",
          "init after the seal answers INVALID_STATE and registers none — so it must run before it")
    f.reset()
    for u in GET_URIS:
        check(f.call(u).get("found") == "1", "every GET route dispatches through the table: %s" % u)
    for u in POST_URIS:
        check(f.call(u, method="POST").get("found") == "1",
              "every POST route dispatches through the table: %s" % u)

    # ---- list: the served index, joined with the crops, in design §6's shape.
    f.reset()
    k1 = f.row("one.jpg", 111)
    k2 = f.row("two.jpg", 222, status=1, reason=0, fails=2)
    k3 = f.row("three.jpg", 333)
    f.crop("two.jpg", 222, 0.5, -0.25, 1.5, 1)
    f.crops(1)
    f.knob("gen=99 unnamed=4")
    a = f.call(URIS["list"])
    rows = (ref_row(b"one.jpg", 111, k1, 1, 0, 0, None, True, 4096)[1]
            + ref_row(b"two.jpg", 222, k2, 1, 0, 2, (222, 0.5, -0.25, 1.5, 1), False, 4096)[1]
            + ref_row(b"three.jpg", 333, k3, 1, 0, 0, None, False, 4096)[1])
    want = ('{"card":"ok","count":3,"cap":2048,"unnamed":4,"gen":99,"photos":['.encode()
            + rows + b"]}")
    check(pd(a.get("status", "")) == b"200 OK", "list answers 200 (status %s)" % a.get("status"))
    check(pd(a.get("body", "")) == want, "list body is §6's document, byte for byte")
    check(pd(a.get("ctype", "")) == b"application/json" and pd(a.get("cc", "")) == b"no-store",
          "list says json and no-store")
    check(a.get("xniff", "") == "", "list carries no nosniff (§6 gives it to the images only)")
    check(a.get("term") == "1" and a.get("rc") == "0", "list ends on its terminator")
    check(a.get("viol") == "0" and a.get("holds") == "0" and a.get("ncard") == "0",
          "list takes no card lock: rows and crops come from the worker (§6)")
    ch = [int(x) for x in pd(a.get("chunks", "")).split(b":")]
    check(all(x <= 2048 for x in ch), "no list chunk is over the 2 kB buffer")

    f.reset()
    ks = [f.row("p%02d.jpg" % i, 1000 + i) for i in range(20)]
    f.crops(0)
    a = f.call(URIS["list"])
    body = pd(a.get("body", ""))
    rows = b"".join(ref_row(("p%02d.jpg" % i).encode(), 1000 + i, ks[i], 1, 0, 0, None, i == 0,
                            60000)[1]
                    for i in range(20))
    check(body.endswith(b"]}") and rows in body and int(a.get("legs", "0")) > 4,
          "the flushes keep one document: 20 rows in %s legs" % a.get("legs"))

    f.reset()
    f.row("one.jpg", 111)
    f.crops(-1)
    a = f.call(URIS["list"])
    check(b'"crop":null' in pd(a.get("body", "")) and a.get("rc") == "0",
          "crops_load's -1 is every crop null (§6), and the answer is still 200")
    f.knob("nomem=1")
    a = f.call(URIS["list"])
    check(pd(a.get("status", "")) == b"503 Service Unavailable"
          and pd(a.get("body", "")) == b'{"error":"out of memory"}' and a.get("legs") == "1",
          "no PSRAM for the snapshot is 503 out of memory, one body and all")
    f.knob("nomem=0")
    f.knob("rowcount=3000")
    a = f.call(URIS["list"])
    check(b'"count":3000' in pd(a.get("body", "")) and b'"one.jpg"' in pd(a.get("body", ""))
          and a.get("rc") == "0",
          "count is what orb_photo_rows answered; the rows sent are the snapshot's")


def ck_httpx2(f):
    """the gates and the hostile queries: §8's rows that must never reach the card."""
    for who, knob, body in (
            ("unmounted", "mounted=0", b'{"error":"no card","card":"none"}'),
            ("ensure", "ensure=-1", b'{"error":"no card","card":"none"}'),
            ("jobs", "jobs=1", b'{"error":"the card is busy","retry":"later"}'),
            ("theme", "theme=1", b'{"error":"the card is busy","retry":"later"}')):
        for name, meth in (("list", "GET"), ("preview", "GET"), ("cropjpg", "GET"),
                           ("orig", "GET"), ("add", "POST"), ("crop", "POST"),
                           ("delete", "POST"), ("delete-all", "POST")):
            u = URIS[name]
            f.reset()
            f.file("images/album_app/a.jpg", 40)
            f.knob(knob)
            if name == "add":
                q = "name=a.jpg&part=orig"
                f.jpeg(40)
                f.knob("clen=40")                   # a body that would pass, were the card free
            elif name == "crop":
                q = "name=a.jpg"
                cb = '{"size":40,"cx":0.5,"cy":0.5,"zoom":1,"rot":0}'
                f.body(cb)
                f.knob("clen=%d" % len(cb))
            else:
                q = "name=a.jpg" if name not in ("list", "delete-all") else ""
            a = f.call(u, q, method=meth)
            check(pd(a.get("status", "")) == b"503 Service Unavailable"
                  and pd(a.get("body", "")) == body and a.get("holds") == "0"
                  and a.get("ncard") == "0",
                  "gate %s on %s: §6's 503 before any lock or file" % (who, u))

    for q, why in (("name=a%2Fb%2Fc.jpg", b"not a photo name"),
                   ("name=..%2Fb.jpg", b"not a photo name"),
                   ("name=a%zzb.jpg", b"name has a bad %-escape"),
                   ("name=a.jpg&name=b.jpg", b"name is given more than once"),
                   ("name=", b"not a photo name"),
                   ("", b"name is missing")):
        f.reset()
        a = f.call(URIS["preview"], q)
        check(pd(a.get("status", "")).startswith(b"400") and why in pd(a.get("body", ""))
              and a.get("ncard") == "0" and a.get("holds") == "0",
              "preview's name rule is §6's, before the gate: %s" % why.decode())
    f.reset()
    f.knob("mounted=0")
    a = f.call(URIS["orig"], "name=a%2Fb%2Fc.jpg")
    check(b"not a photo name" in pd(a.get("body", "")), "orig judges the name before the gate")
    f.reset()
    f.knob("qcap=1024")
    for u in URIS.values():
        if u in (URIS["state"], URIS["settings"]):
            continue            # gal7-4's two routes read no query at all: neither a 414
                                # nor anything else hangs on one, so the 1024 rule is crop's
                                # family's, and these two stand outside that family.
        a = f.call(u, "name=" + "a" * 2000,
                   method="POST" if u in POST_URIS else "GET")
        check(pd(a.get("status", "")) == b"414 Request-URI Too Long"
              and pd(a.get("body", "")) == b'{"error":"the query is too long"}',
              "a query over 1024 is 414: refused, not truncated, on %s" % u)
    a = f.call(URIS["orig"], "name=a.jpg", method="POST")
    check(a.get("found") == "0", "a POST to a GET route dispatches to nothing (§6's methods)")
    a = f.call(URIS["add"], "name=a.jpg&part=orig")
    check(a.get("found") == "0", "a GET to a POST route dispatches to nothing too")


def ck_httpx3(f):
    """every streaming case of rule 7, and every 404 the reads answer."""
    for size, chunks in ((300, b"300"), (32768, b"32768"), (32769, b"32768:1"),
                         (65536, b"32768:32768"), (65537, b"32768:32768:1")):
        f.reset()
        f.file("images/album_app/a.jpg", 444)            # the original's size; a lying row too
        k = f.key("a.jpg", 444)
        f.file("images/album_app/.cache/%s.jpg" % k, size)
        f.row("a.jpg", 999)
        a = f.call(URIS["preview"], "name=a.jpg")
        check(pd(a.get("status", "")) == b"200 OK" and pd(a.get("body", "")) == pat(size)
              and pd(a.get("chunks", "")) == chunks and a.get("term") == "1" and a.get("rc") == "0",
              "preview of %d B streams %s over a stale row and ends on its terminator"
              % (size, chunks.decode()))
        check(pd(a.get("ctype", "")) == b"image/jpeg" and pd(a.get("xniff", "")) == b"nosniff"
              and pd(a.get("cc", "")) == b"no-store", "preview is image/jpeg, no-store, nosniff (§6)")
        check(a.get("viol") == "0" and a.get("maxdepth") == "1",
              "the lock never nests and never covers a send (rule 7)")
        pieces = size // 32768 + (1 if size % 32768 else 0)
        check(a.get("holds") == str(pieces + 3),
              "one hold for the stat, one for open+size, one per piece, one for close "
              "(got %s for %d pieces)" % (a.get("holds"), pieces))
        check(a.get("opens") == "1" and int(a.get("ncard", "0")) == pieces + 4,
              "every card call sits in a hold: %s at the syscall for %d pieces"
              % (a.get("ncard"), pieces))
        check(a.get("pagecards") == str(pieces),
              "the stream loop renews the page's card lease once per piece and only once "
              "(ruling 28 revised; got %s for %d pieces)" % (a.get("pagecards"), pieces))

    f.reset()
    f.file("images/album_app/b.jpg", 66000)
    a = f.call(URIS["orig"], "name=b.jpg")
    check(pd(a.get("body", "")) == pat(66000)
          and pd(a.get("chunks", "")) == b"32768:32768:464"
          and pd(a.get("ctype", "")) == b"image/jpeg" and a.get("viol") == "0",
          "orig streams the file itself in ≤ 32 kB pieces")
    check(a.get("pagecards") == "3",
          "orig's three pieces each stamp the page's card lease, and nothing else does (got %s)"
          % a.get("pagecards"))
    f.reset()
    f.file("images/album_app/h.heic", 500)
    check(pd(f.call(URIS["orig"], "name=h.heic").get("ctype", "")) == b"application/octet-stream",
          "orig types a non-JPEG name as bytes (§6)")
    f.reset()
    f.file("images/album_app/U.JPG", 500)
    check(pd(f.call(URIS["orig"], "name=U.JPG").get("ctype", "")) == b"image/jpeg",
          "orig's extension rule ignores case (§6)")

    f.reset()
    f.file("images/album_app/a.jpg", 100)
    a = f.call(URIS["preview"], "name=a.jpg")
    check(pd(a.get("status", "")) == b"404 Not Found"
          and pd(a.get("body", "")) == b'{"error":"no preview for that photo yet"}'
          and a.get("viol") == "0" and a.get("holds") == "2" and a.get("xniff", "") == "",
          "a cache the worker has not filled is 404 in §6's words, under holds, with no image headers")
    f.reset()
    f.file("images/album_app/a.jpg", 100)
    check(pd(f.call(URIS["cropjpg"], "name=a.jpg").get("body", ""))
          == b'{"error":"no crop image for that photo yet"}', "the crop route's own 404 (§6)")
    a = f.call(URIS["preview"], "name=z.jpg")
    check(pd(a.get("status", "")) == b"404 Not Found"
          and pd(a.get("body", "")) == b'{"error":"no photo by that name"}'
          and a.get("holds") == "1" and a.get("viol") == "0",
          "no original is §6's shared 404, the stat holding the card exactly once")
    check(a.get("pagecards") == "0",
          "a refused read is no card piece: it does not renew the page's lease")
    check(pd(f.call(URIS["orig"], "name=z.jpg").get("body", ""))
          == b'{"error":"no photo by that name"}', "orig: no photo, the same 404")
    f.reset()
    a = f.call(URIS["list"])
    check(pd(a.get("status", "")) == b"200 OK" and a.get("pagecards") == "0",
          "list answers from the table and stamps no lease: only loops that take the card "
          "piece by piece renew it")


def ck_httpx4(f):
    """the card refusing, and the heap refusing: rule 7's two error halves."""
    for fail in (0, 1000):
        f.reset()
        f.file("images/album_app/a.jpg", 444)
        k = f.key("a.jpg", 444)
        f.file("images/album_app/.cache/%s.jpg" % k, 40000)
        f.knob("readfail=%d" % fail)
        a = f.call(URIS["preview"], "name=a.jpg")
        if fail == 0:
            check(pd(a.get("status", "")) == b"500 Internal Server Error"
                  and pd(a.get("body", "")) == b'{"error":"the card refused the read"}'
                  and a.get("rc") == "0" and a.get("viol") == "0" and a.get("holds") == "4"
                  and a.get("xniff", "") == "" and int(a.get("ncard", "0")) == 5,
                  "a read that fails before the first chunk is §6's 500, whole, image headers and all unspent")
        else:
            check(pd(a.get("status", "")) == b"200 OK" and a.get("term") == "0"
                  and a.get("rc") != "0"
                  and pd(a.get("body", "")) == pat(40000)[:32768] and a.get("viol") == "0"
                  and a.get("holds") == "5",
                  "a read that fails mid-body stops the stream: no terminator, no lie (rule 7)")
    f.reset()
    f.file("images/album_app/a.jpg", 444)
    k = f.key("a.jpg", 444)
    f.file("images/album_app/.cache/%s.jpg" % k, 32768)
    f.knob("readfail=32768")
    a = f.call(URIS["preview"], "name=a.jpg")
    check(a.get("rc") == "0" and a.get("term") == "1" and a.get("holds") == "4"
          and pd(a.get("body", "")) == pat(32768),
          "a read at the size boundary never happens: the stream closed on EOF, clean")

    f.reset()
    f.file("images/album_app/a.jpg", 444)
    k = f.key("a.jpg", 444)
    f.file("images/album_app/.cache/%s.jpg" % k, 1000)
    f.knob("nomem=1")
    a = f.call(URIS["preview"], "name=a.jpg")
    check(pd(a.get("body", "")) == b'{"error":"out of memory"}' and a.get("holds") == "3"
          and int(a.get("ncard", "0")) == 4 and a.get("viol") == "0",
          "no PSRAM for the piece is 503 out of memory, after closing the fd under its own hold")

    # ruling 29 (owner 2026-11-19): the grid's thumbnail is the dial's own .th, served whole as bytes
    f.reset()
    f.file("images/album_app/a.jpg", 444)
    k = f.key("a.jpg", 444)
    f.file("images/album_app/.cache/%s.th" % k, 18432)
    a = f.call(URIS["thumb"], "name=a.jpg")
    check(pd(a.get("status", "")) == b"200 OK" and pd(a.get("body", "")) == pat(18432)
          and pd(a.get("ctype", "")) == b"application/octet-stream" and a.get("viol") == "0",
          "thumb serves the photo's 18 KB .th whole, as bytes (ruling 29)")
    f.reset()
    f.file("images/album_app/a.jpg", 444)
    a = f.call(URIS["thumb"], "name=a.jpg")
    check(pd(a.get("status", "")) == b"404 Not Found"
          and pd(a.get("body", "")) == b'{"error":"no thumbnail for that photo yet"}',
          "a thumbnail the worker has not made is the route's own 404")
    a = f.call(URIS["thumb"], "name=z.jpg")
    check(pd(a.get("body", "")) == b'{"error":"no photo by that name"}',
          "thumb of no photo is the shared 404, like the preview's")

    # gal8-2: a v'd thumbnail is kept by the browser for good (a new crop is a new v, so a kept
    # one is never stale); no v is no-store as before, and only a 200 is ever kept
    keep = b"private, max-age=31536000, immutable"
    f.reset()
    f.file("images/album_app/a.jpg", 444)
    k = f.key("a.jpg", 444)
    f.file("images/album_app/.cache/%s.th" % k, 18432)
    f.file("images/album_app/.cache/%s.jpg" % k, 1000)
    a = f.call(URIS["thumb"], "name=a.jpg&v=1f2e3d4c")
    check(pd(a.get("status", "")) == b"200 OK" and pd(a.get("body", "")) == pat(18432)
          and pd(a.get("cc", "")) == keep and pd(a.get("xniff", "")) == b"nosniff",
          "thumb with v is the same 18 KB, immutable for a year, still nosniff (gal8-2)")
    a = f.call(URIS["thumb"], "v=1f2e3d4c&name=a.jpg")
    check(pd(a.get("cc", "")) == keep, "v before the name is the same v")
    a = f.call(URIS["thumb"], "name=a.jpg")
    check(pd(a.get("status", "")) == b"200 OK" and pd(a.get("cc", "")) == b"no-store",
          "thumb without v stays no-store, as it was")
    a = f.call(URIS["thumb"], "name=a.jpg&v=")
    check(pd(a.get("status", "")) == b"200 OK" and pd(a.get("cc", "")) == b"no-store",
          "an empty v names no version: no-store")
    a = f.call(URIS["thumb"], "name=a.jpg&v=1&v=2")
    check(pd(a.get("status", "")) == b"200 OK" and pd(a.get("cc", "")) == b"no-store",
          "v given twice names no one version: no-store")
    a = f.call(URIS["thumb"], "name=a.jpg&vv=1f2e3d4c")
    check(pd(a.get("cc", "")) == b"no-store", "a key that merely starts with v is not v")
    a = f.call(URIS["thumb"], "name=a.jpg&v=" + "0" * 17)
    check(pd(a.get("status", "")) == b"200 OK" and pd(a.get("cc", "")) == b"no-store",
          "a v past 16 characters is not one the page sends: no-store, still served")
    a = f.call(URIS["preview"], "name=a.jpg&v=1f2e3d4c")
    check(pd(a.get("status", "")) == b"200 OK" and pd(a.get("cc", "")) == b"no-store",
          "after a kept thumbnail the next image route is no-store again: only the thumb keeps")
    a = f.call(URIS["thumb"], "name=..%2Fb.jpg&v=1f2e3d4c")      # gal8-3: a/b.jpg is an album path now
    check(pd(a.get("status", "")) == b"400 Bad Request"
          and pd(a.get("body", "")) == b'{"error":"not a photo name"}'
          and pd(a.get("cc", "")) == b"no-store",
          "a bad name with v is still refused, and the refusal is no-store")
    a = f.call(URIS["thumb"], "name=z.jpg&v=1f2e3d4c")
    check(pd(a.get("status", "")) == b"404 Not Found" and pd(a.get("cc", "")) == b"no-store",
          "a photo that is not there, with v: the 404 is no-store")
    f.reset()
    f.file("images/album_app/a.jpg", 444)
    a = f.call(URIS["thumb"], "name=a.jpg&v=1f2e3d4c")
    check(pd(a.get("body", "")) == b'{"error":"no thumbnail for that photo yet"}'
          and pd(a.get("cc", "")) == b"no-store",
          "a thumbnail not made yet, with v: the 404 is no-store, so the made one is fetched later")
    f.file("images/album_app/.cache/%s.th" % k, 18432)
    f.knob("jobs=1")
    a = f.call(URIS["thumb"], "name=a.jpg&v=1f2e3d4c")
    check(pd(a.get("status", "")) == b"503 Service Unavailable" and pd(a.get("cc", "")) == b"no-store",
          "a busy card's 503, with v, is no-store: the page tries again")
    f.knob("jobs=0")
    f.file("images/album_app/.cache/%s.jpg" % k, 1000)
    a = f.call(URIS["preview"], "name=a.jpg")
    check(pd(a.get("status", "")) == b"200 OK" and pd(a.get("cc", "")) == b"no-store",
          "and a refusal leaves no keep behind for the next image route")

    f.reset()
    f.row("one.jpg", 111)
    f.row("two.jpg", 222)
    f.crops(0)
    f.knob("sendfail=2")                       # the head leg rode, the rows leg dies
    a = f.call(URIS["list"])
    check(a.get("rc") != "0" and a.get("term") == "0"
          and pd(a.get("body", "")).endswith(b'"photos":['),
          "a dead send leg ends the list mid-stream, the terminator not sent (h_sd_ls's lesson)")
    check(a.get("viol") == "0", "and it still broke no lock rule")


def ck_httpx8(f):
    """§6's delete-all: three folders, the name rule, the wall budget, and what it owes back."""
    f.reset()
    f.file("images/album_app/w1.jpg", 10)
    f.file("images/album_app/w2.jpg", 10)
    f.file("images/album_app/.hidden", 10)                  # the rule refuses a leading dot
    f.file("images/album_app/pipe|.jpg", 10)                # and a character FAT refuses
    f.file("images/album_app/.cache/deadbeefcafe.jpg", 10)
    f.file("images/album_app/.cache/deadbeefcafe.th", 10)
    f.file("images/album_app/.up/orig.tmp", 10)
    f.row("w1.jpg", 10)
    a = f.call(URIS["delete-all"], method="POST")
    check(pd(a.get("status", "")) == b"200 OK"
          and pd(a.get("body", "")) == b'{"state":"deleted","photos":2,"cache":2,"kept":2,"failed":0}',
          "delete-all empties the three folders and counts what the rule kept: %s"
          % pd(a.get("body", ""))[:80])
    check(pd(a.get("log", "")).startswith(b"q(*,5000) ")
          and pd(a.get("log", "")).endswith(b"iv rs "),
          "one quiesce of every photo, the three folders, then invalidate and resume (§6)")
    check(b".hidden" not in pd(a.get("un", "")) and b"pipe|" not in pd(a.get("un", "")),
          "names the photo rule refuses in Photos/ stay standing, and are the kept count")
    check(pd(a.get("un", "")).count(b"orig.tmp") == 1, "up/'s temp goes too: the uninstall is real")
    check(a.get("req") == "0" and a.get("viol") == "0" and a.get("maxdepth") == "1",
          "delete-all queues nothing of its own and broke no lock rule")
    a = f.call(URIS["delete-all"], method="POST")
    check(pd(a.get("body", "")) == b'{"state":"deleted","photos":0,"cache":0,"kept":2,"failed":0}',
          "a card with nothing left to remove is \"deleted\" with zeroes, not an error")

    f.reset()                                        # a folder where a photo should be
    f.file("images/album_app/keepdir.jpg", 10)
    f.file("images/album_app/sub/inner.jpg", 10)
    a = f.call(URIS["delete-all"], method="POST")
    check(pd(a.get("body", "")) == b'{"state":"deleted","photos":1,"cache":0,"kept":1,"failed":0}',
          "a folder in Photos/ is left by the rule and counted kept (§8)")

    f.reset()                              # past the 4 s budget: "more", then the next call ends it
    for i in range(1, 6):
        f.file("images/album_app/w%d.jpg" % i, 10)
    f.knob("now=0 step=1000000")                      # every clock read burns a second
    a = f.call(URIS["delete-all"], method="POST")
    body = pd(a.get("body", ""))
    check(pd(a.get("status", "")) == b"200 OK" and b'"state":"more"' in body
          and a.get("resume") == "0" and a.get("inval") == "0" and a.get("quies") == "1",
          "past the budget the call stops at \"more\" without resuming or invalidating (§6)")
    n = int(body.split(b'"photos":')[1].split(b",")[0])
    check(0 < n < 5, "\"more\" counted only what this call removed (%d of 5)" % n)
    f.knob("step=0")
    a = f.call(URIS["delete-all"], method="POST")
    m = int(pd(a.get("body", "")).split(b'"photos":')[1].split(b",")[0])
    check(b'"state":"deleted"' in pd(a.get("body", "")) and m == 5 - n
          and a.get("resume") == "1" and a.get("inval") == "1",
          "the next call takes the rest and is \"deleted\", resumed and invalidated (§11.5)")

    f.reset()
    f.file("images/album_app/w1.jpg", 10)
    f.knob("qrc=263")
    a = f.call(URIS["delete-all"], method="POST")
    check(pd(a.get("status", "")) == b"503 Service Unavailable"
          and pd(a.get("body", "")) ==
              b'{"error":"the gallery is busy with that photo","retry":"later"}'
          and a.get("nunlink") == "0" and a.get("resume") == "1",
          "delete-all mid-conversion is 503, nothing removed, the worker resumed (§8)")
    for knob in ("mounted=0", "jobs=1", "theme=1"):
        f.reset()
        f.file("images/album_app/w1.jpg", 10)
        f.knob(knob)
        a = f.call(URIS["delete-all"], method="POST")
        check(pd(a.get("status", "")) == b"503 Service Unavailable" and a.get("nunlink") == "0"
              and a.get("quies") == "0" and a.get("holds") == "0",
              "delete-all with %s: §6's 503 before the quiesce" % knob)

    f.reset()                              # a folder that is not there is empty
    f.rmdir("images/album_app/.cache")
    a = f.call(URIS["delete-all"], method="POST")
    check(pd(a.get("body", "")) == b'{"state":"deleted","photos":0,"cache":0,"kept":0,"failed":0}'
          and a.get("viol") == "0",
          "a cache folder that is not there is empty, not an error (§6's last line)")

    # §8's whole uninstall picture, in one call.
    f.reset()
    for i in range(1, 6):
        f.file("images/album_app/p%d.jpg" % i, 20)
    f.file("images/album_app/sub/inner.jpg", 20)          # a folder, and a file inside it
    f.file("images/album_app/._x.jpg", 20)                # hidden: the rule refuses it
    f.file("images/album_app/%s.jpg" % ("n" * 59), 20)    # 60 bytes: too long for the rule
    keys = [f.key("k%d.jpg" % i, 100 * i) for i in range(1, 6)]
    for kk in keys:
        f.file("images/album_app/.cache/%s.jpg" % kk, 20)
    f.file("images/album_app/.cache/index.bin", 20)               # the worker's own, gone with the cache
    f.file("images/album_app/.cache/crops.json", 20)
    f.file("images/album_app/.up/preview.tmp", 20)
    a = f.call(URIS["delete-all"], method="POST")
    want = ('{"state":"deleted","photos":5,"cache":%d,"kept":3,"failed":0}'
            % (len(keys) + 2)).encode()
    check(pd(a.get("body", "")) == want, "the uninstall takes the three folders and counts them: %s"
          % pd(a.get("body", ""))[:80])
    check(pd(a.get("log", "")).startswith(b"q(*,5000) ") and pd(a.get("log", "")).endswith(b"iv rs "),
          "quiesce first in the log, invalidate and resume last (§6)")
    check(f.exists("images/album_app/sub/inner.jpg") and f.exists("images/album_app/sub"),
          "the folder and the file inside it stand: delete-all never recurses (§8)")
    check(f.exists("images/album_app/._x.jpg")
          and f.exists("images/album_app/%s.jpg" % ("n" * 59)),
          "the hidden name and the 60-byte name stand, and are two of the three kept")
    check(not f.exists("images/album_app/.cache/index.bin")
          and not f.exists("images/album_app/.cache/crops.json"),
          "the whole cache goes, the worker's own files with it (§2's line for delete-all)")

    # the fake clock 1.5 s per call: "more" after the third, then the repeats drain it.
    f.reset()
    for i in range(1, 6):
        f.file("images/album_app/p%d.jpg" % i, 20)
    f.knob("now=0 step=1500000")
    a = f.call(URIS["delete-all"], method="POST")
    n = int(pd(a.get("body", "")).split(b'"photos":')[1].split(b",")[0])
    check(b'"state":"more"' in pd(a.get("body", "")) and n == 3
          and a.get("resume") == "0" and a.get("inval") == "0",
          "a clock running 1.5 s per call stops after the third unlink on \"more\", no resume (%d)" % n)
    f.knob("step=0")
    seen = n                                        # what the first call already took
    for _ in range(6):
        a = f.call(URIS["delete-all"], method="POST")
        seen += int(pd(a.get("body", "")).split(b'"photos":')[1].split(b",")[0])
        if b'"state":"deleted"' in pd(a.get("body", "")):
            break
    check(b'"state":"deleted"' in pd(a.get("body", "")) and seen == 5
          and a.get("resume") == "1" and a.get("inval") == "1",
          "the page's loop reaches \"deleted\" with all five counted (%d over the calls)" % seen)

    # a Photos/ that is not there at all is empty, and says so.
    f.reset()
    f.rmdir("images/album_app")
    a = f.call(URIS["delete-all"], method="POST")
    check(pd(a.get("body", "")) == b'{"state":"deleted","photos":0,"cache":0,"kept":0,"failed":0}',
          "a Photos/ folder that is not there is empty, not an error (§6)")

    # the batch rule, counted: sixty-four names to a hold.
    f.reset()
    for i in range(70):
        f.file("images/album_app/b%02d.jpg" % i, 4)
    a = f.call(URIS["delete-all"], method="POST")
    check(pd(a.get("body", "")) == b'{"state":"deleted","photos":70,"cache":0,"kept":0,"failed":0}',
          "seventy names is two batches of the readdir rule, and all seventy go (§7)")
    check(a.get("holds") == "81" and a.get("maxdepth") == "1" and a.get("viol") == "0",
          "the batch is exactly 64 wide: three readdir holds, seventy unlink holds, one each for "
          "the opendir and the closedir, and the two empty folders three apiece (got %s)"
          % a.get("holds"))


def ck_httpx9(f):
    """gal3-6's own review items: the query's verdicts, the refused delete, the failed
    close and short write, the walk's budget, and the refusal that owes the pipe."""

    # item 2: no '?' at all is the empty query, not a long one.
    f.reset()
    f.row("one.jpg", 111)
    f.knob("qerr=261")
    a = f.call(URIS["list"])
    check(pd(a.get("status", "")) == b"200 OK" and b'"count":1' in pd(a.get("body", "")),
          "GET /list with no query line at all answers the list (item 2)")
    a = f.call(URIS["delete-all"], method="POST")
    check(b'"state":"deleted"' in pd(a.get("body", "")),
          "POST /delete-all with no query line at all still deletes (item 2)")
    a = f.call(URIS["preview"])
    check(pd(a.get("status", "")) == b"400 Bad Request"
          and pd(a.get("body", "")) == b'{"error":"name is missing"}',
          "GET /preview with no query line is the missing-name 400, not a 414 (item 2)")
    f.knob("qerr=45060")
    a = f.call(URIS["list"])
    check(pd(a.get("status", "")) == b"414 Request-URI Too Long"
          and pd(a.get("body", "")) == b'{"error":"the query is too long"}',
          "a query that will not fit is 414, by httpd's own truncation code (item 2)")
    a = f.call(URIS["delete-all"], method="POST")
    check(pd(a.get("status", "")) == b"414 Request-URI Too Long" and a.get("nunlink") == "0",
          "delete-all's query refused for length is 414 before the quiesce (item 2)")
    f.knob("qerr=258")
    a = f.call(URIS["list"])
    check(pd(a.get("status", "")) == b"400 Bad Request"
          and pd(a.get("body", "")) == b'{"error":"bad request"}',
          "any other verdict on the request line is a 400 bad request (item 2)")
    a = f.call(URIS["add"], method="POST")
    check(pd(a.get("status", "")) == b"400 Bad Request" and a.get("nmkdir") == "0",
          "and it stands on POSTs too, before any card work (item 2)")

    # item 3: a directory is not a photo, and a refused unlink touches nothing else.
    f.knob("qerr=0")
    f.reset()
    f.file("images/album_app/sub/inner.jpg", 10)
    a = f.call(URIS["delete"], "name=sub", method="POST")
    check(pd(a.get("status", "")) == b"404 Not Found"
          and pd(a.get("body", "")) == b'{"error":"no photo by that name"}'
          and a.get("nunlink") == "0" and a.get("quies") == "0" and a.get("resume") == "0"
          and f.exists("images/album_app/sub"),
          "delete of a directory is the 404, and the unlink is never attempted (item 3)")
    f.reset()
    f.file("images/album_app/d.jpg", 300)
    k = f.key("d.jpg", 300)
    f.file("images/album_app/.cache/%s.jpg" % k, 20)
    f.row("d.jpg", 300)
    f.knob("uf=d.jpg")
    a = f.call(URIS["delete"], "name=d.jpg", method="POST")
    check(pd(a.get("status", "")) == b"500 Internal Server Error"
          and pd(a.get("body", "")) == b'{"error":"the card refused the delete"}'
          and a.get("nunlink") == "1" and a.get("cs") == "0" and a.get("inval") == "0"
          and a.get("resume") == "1",
          "a card that refuses the unlink answers 500, resumed, and touched nothing else (item 3)")
    check(f.exists("images/album_app/d.jpg") and f.exists("images/album_app/.cache/%s.jpg" % k),
          "the photo and its caches all still stand after the refused delete (item 3)")

    # item 3 again, delete-all's shape: the failed file is not counted deleted.
    f.reset()
    for i in (1, 2, 3):
        f.file("images/album_app/p%d.jpg" % i, 20)
    f.knob("uf=p2.jpg")
    a = f.call(URIS["delete-all"], method="POST")
    b9 = pd(a.get("body", ""))
    check(b'"failed":1' in b9 and b'"photos":2' in b9 and b'"state":"deleted"' in b9
          and a.get("resume") == "1" and a.get("inval") == "1" and f.exists("images/album_app/p2.jpg"),
          "delete-all counts the refused unlink in failed, not in photos (item 3) %r" % b9[:90])
    f.knob("now=0 step=4100000")              # the budget, but only one file is left
    a = f.call(URIS["delete-all"], method="POST")
    b9 = pd(a.get("body", ""))
    check(b'"state":"deleted"' in b9 and b'"failed":1' in b9 and b'"photos":0' in b9,
          "the p2 that stands is reported failed again on the next call's answer (item 3)")

    # item 6: the budget stops the whole walk, not just the unlinks in this batch.
    f.reset()
    for i in range(70):
        f.file("images/album_app/b%02d.jpg" % i, 4)
    f.knob("now=0 step=4100000")
    a = f.call(URIS["delete-all"], method="POST")
    check(pd(a.get("body", "")) == b'{"state":"more","photos":1,"cache":0,"kept":0,"failed":0}'
          and 60 < int(a.get("nbatch")) < 70 and a.get("nunlink") == "1",
          "past the budget the walk takes no further readdir batch and no further folder (item 6)")

    # item 4: a close the card refused is a failed write — nothing is renamed.
    f.reset()
    f.jpeg(40)
    f.knob("clen=40 cerc=16")
    a = f.call(URIS["add"], "name=c4.jpg&part=orig", method="POST")
    check(pd(a.get("status", "")) == b"500 Internal Server Error"
          and pd(a.get("body", "")) == b'{"error":"the card refused the write"}'
          and a.get("nrename") == "0" and b"orig.tmp" in pd(a.get("un", ""))
          and not f.exists("images/album_app/c4.jpg")
          and not f.exists("images/album_app/.up/orig.tmp"),
          "a failed close at the commit is 500, the temp gone, the name never filed (item 4)")

    # item 5: a write that answers short is the card having no room, not a 500.
    f.reset()
    f.jpeg(40)
    f.knob("clen=40 piece=16 wshort=8")
    a = f.call(URIS["add"], "name=c5.jpg&part=orig", method="POST")
    check(pd(a.get("status", "")) == b"507 Insufficient Storage"
          and pd(a.get("body", "")) == b'{"error":"the card filled up"}'
          and a.get("nrename") == "0" and not f.exists("images/album_app/c5.jpg"),
          "a positive short write is 507 with the temp cleared (item 5)")
    f.reset()
    f.jpeg(40)
    f.knob("clen=40 piece=16 wrc=0")
    a = f.call(URIS["add"], "name=c5b.jpg&part=orig", method="POST")
    check(pd(a.get("status", "")) == b"507 Insufficient Storage",
          "a write that took nothing is the same 507 (item 5)")

    # item 7: under the threshold the pipe drains; over it, the connection resets.
    f.reset()
    f.jpeg(2000)
    f.knob("clen=2000 te=1 piece=512")
    a = f.call(URIS["add"], "name=a.jpg&part=orig", method="POST")
    check(pd(a.get("status", "")) == b"411 Length Required" and a.get("nabort") == "0"
          and a.get("nrecv") == "4",
          "a 2000-byte body left after the 411 drains in four pieces, connection kept (item 7)")
    f.reset()
    f.jpeg(2000)
    f.knob("clen=2000 te=1")
    a = f.call(URIS["add"], "name=a.jpg&part=orig", method="POST")
    check(a.get("nrecv") == "1" and a.get("nabort") == "0",
          "and one recv when the pipe can hand the whole 2000 over (item 7)")
    f.reset()
    f.knob("clen=100000 te=1")
    a = f.call(URIS["add"], "name=a.jpg&part=orig", method="POST")
    check(pd(a.get("status", "")) == b"411 Length Required"
          and a.get("nabort") == "1" and a.get("rc") == "-1",
          "over the threshold the answer goes and the connection resets behind it (item 7)")
    f.reset()
    f.file("images/album_app/that.jpg", 300)
    f.jpeg(100000)
    f.knob("clen=100000 piece=60000")
    a = f.call(URIS["add"], "name=that.jpg&part=orig", method="POST")
    check(pd(a.get("status", "")) == b"409 Conflict" and a.get("nabort") == "1"
          and a.get("rc") == "-1",
          "and so is the 409 that stands over a body nobody will read (item 7)")
    f.reset()
    f.file("images/album_app/that.jpg", 300)
    f.jpeg(4000)
    f.knob("clen=4000")
    a = f.call(URIS["add"], "name=that.jpg&part=orig", method="POST")
    check(pd(a.get("status", "")) == b"409 Conflict" and a.get("nabort") == "0"
          and a.get("nrecv") == "1" and a.get("rc") == "0",
          "under it the same 409 drains its 4000 bytes and the connection stands (item 7)")


def run_all2(f):
    ck_httpx(f)
    ck_httpx2(f)
    ck_httpx3(f)
    ck_httpx4(f)
    ck_httpx5(f)
    ck_httpx6(f)
    ck_httpx7(f)
    ck_httpx8(f)
    ck_httpx9(f)
    ck_httpx10(f)
    ck_httpx11(f)
    ck_httpx12(f)
    ck_perm(f)


def ck_perm(f):
    """§71 rulings 3-5: every route works on the tree of the app whose token it carried, inside a
    claimed window, and a page of one app never lists, reads, writes or deletes another's files."""
    def st(a):
        return pd(a.get("status", ""))

    def bd(a):
        return pd(a.get("body", ""))

    # two apps' trees on one card; the route is album_app's
    f.reset()
    f.file("images/album_app/a.jpg", 400)
    f.row("a.jpg", 400)
    f.file("images/pb/x.jpg", 500)
    kx = f.key("x.jpg", 500)
    f.file("images/pb/.cache/%s.jpg" % kx, 300)
    f.file("images/pb/.cache/%s.disc" % kx, 300)
    for route, method, q in (("orig", "GET", "name=x.jpg"), ("preview", "GET", "name=x.jpg"),
                             ("thumb", "GET", "name=x.jpg"), ("cropjpg", "GET", "name=x.jpg"),
                             ("delete", "POST", "name=x.jpg")):
        a = f.call(URIS[route], q, method=method)
        check(a.get("foreign") == "0" and st(a) != b"200 OK" and f.exists("images/pb/x.jpg"),
              "§71.3: %s of a name only another app holds touches nothing of its tree (%s %s)"
              % (route, st(a), pd(a.get("foreignlast", ""))))
    for hostile in ("..%2Fpb%2Fx.jpg", "%2E%2E%2Fpb%2Fx.jpg", "%2Fsd%2Fimages%2Fpb%2Fx.jpg",
                    ".cache%2F" + kx + ".jpg", ".up%2Fx", "..%5Cpb%5Cx.jpg"):
        a = f.call(URIS["orig"], "name=" + hostile)
        check(st(a) in (b"400 Bad Request", b"404 Not Found") and a.get("foreign") == "0"
              and a.get("opens") == "0",
              "§71.3: a hostile name (%s) is refused as a name and opens nothing (%s)" % (hostile, st(a)))
    a = f.call(URIS["delete-all"], method="POST")
    check(st(a) == b"200 OK" and a.get("foreign") == "0" and f.exists("images/pb/x.jpg")
          and f.exists("images/pb/.cache/%s.jpg" % kx) and not f.exists("images/album_app/a.jpg"),
          "§71.3: delete-all empties the route app's tree and nothing of another's (%r)" % bd(a)[:80])
    check(f.exists("images/album_app/.cache") and f.exists("images/album_app/.up"),
          "§71.2: delete-all leaves the engine's own two folders standing")

    # the same card, the other app's page: its routes touch only its own tree
    f.reset()
    f.file("images/album_app/a.jpg", 400)
    f.file("images/pb/x.jpg", 500)
    f.knob("rslug=pb")
    a = f.call(URIS["delete-all"].replace("/album_app/", "/pb/"), method="POST")
    check(a.get("foreign") == "0" and not f.exists("images/pb/x.jpg")
          and f.exists("images/album_app/a.jpg") and pd(a.get("claimed", "")) == b"pb",
          "§71.3: the other app's delete-all claims for it and empties its tree alone (%r)" % bd(a)[:80])

    # the window: one claim, one unclaim, the handler's own error included
    f.reset()
    f.file("images/album_app/a.jpg", 400)
    f.row("a.jpg", 400)
    a = f.call(URIS["orig"], "name=nope.jpg")
    check(a.get("claims") == "1" and a.get("unclaims") == "1" and st(a) == b"404 Not Found"
          and pd(a.get("claimed", "")) == b"album_app",
          "§71: a route claims the engine for its own app once and gives it back once, an error "
          "answer included (%s claims=%s unclaims=%s)" % (st(a), a.get("claims"), a.get("unclaims")))
    a = f.call(URIS["state"])
    check(a.get("claims") == "1" and a.get("unclaims") == "1", "§71: so does a read of the state")
    for rc, status, body in ((0x103, b"409 Conflict", b'{"error":"another photo app is on the glass"}'),
                             (0x107, b"503 Service Unavailable",
                              b'{"error":"the photo engine is busy: try again"}'),
                             (0x101, b"503 Service Unavailable", b'{"error":"no photo engine"}')):
        f.knob("claimrc=%d" % rc)
        a = f.call(URIS["orig"], "name=a.jpg")
        check(st(a) == status and bd(a) == body and a.get("unclaims") == "0" and a.get("opens") == "0",
              "§71: a claim refused (%#x) answers %s %s, the handler never runs, nothing is owed back"
              % (rc, status.decode(), body.decode()))
    f.knob("claimrc=0")
    f.knob("rslug=-")
    a = f.call(URIS["orig"], "name=a.jpg")
    check(st(a) == b"404 Not Found" and bd(a) == b'{"error":"no route"}' and a.get("claims") == "0",
          "§71: with no route slug the route answers 404 and claims nothing")

    # the root album is the route app's own title, "Photos" when it has none
    f.reset()
    f.alb("", 3)
    a = f.call(URIS["state"])
    check(b'{"name":"Gallery","count":3' in bd(a), "§71: the root album wears the app's title (%r)" % bd(a)[:60])
    f.knob("title=-")
    a = f.call(URIS["state"])
    check(b'{"name":"Photos","count":3' in bd(a), "§71: an app with no title calls its root Photos (%r)" % bd(a)[:60])


def ck_httpx5(f):
    """§7's add: the happy path, the refusals, and every abort, each watched at the syscall."""
    f.reset()
    f.jpeg(40)
    f.knob("clen=40 piece=16")
    a = f.call(URIS["add"], "name=probe.jpg&part=orig", method="POST")
    key = f.key("probe.jpg", 40)
    check(pd(a.get("status", "")) == b"200 OK"
          and pd(a.get("body", "")) == (b'{"state":"written","name":"probe.jpg","part":"orig",'
                                        b'"bytes":40,"key":"' + key.encode() +
                                        b'","queued":false}'),
          "add orig answers §6's written document (%s)" % pd(a.get("body", ""))[:130])
    check(pd(a.get("log", "")) == b"u(orig.tmp) w40 r(probe.jpg) ",
          "the temp is cleared, one write of the body, then the rename (§7.6-8)")
    check(pd(a.get("un", "")) == b"orig.tmp" and pd(a.get("rn", "")) == b"orig.tmp>probe.jpg",
          "the temp's fixed name (§2), the target the query's name")
    check(a.get("nrecv") == "3" and a.get("nwrite") == "1" and a.get("wmax") == "40",
          "three recvs of 16 filled the block once: one write, never more than the body")
    check(a.get("note") == a.get("nwrite"),
          "orb_sd_note_write stands the worker's idle gate aside once per write (§7.7)")
    check(pd(a.get("whead", "")) == b"FFD8FF", "the head was judged on the first three bytes")
    check(a.get("viol") == "0" and a.get("maxdepth") == "1",
          "not one recv inside a hold, and the lock never nested")
    check(a.get("nmkdir") == "4" and a.get("req") == "0",
          "the up/ chain is made with its parents, and part=orig queues nothing (§7.9)")
    check(f.read("images/album_app/probe.jpg") == f.jbytes(40),
          "the bytes stand where the answer says they do")
    check(a.get("holds") == "5",
          "five holds for the whole route: stat, dirs, temp open, write, commit (got %s)"
          % a.get("holds"))


    # §2.8's whole picture: 600 kB in 1460-byte pieces, on the one 32 kB block.
    f.reset()
    f.jpeg(600000)
    f.knob("clen=600000 piece=1460")
    a = f.call(URIS["add"], "name=big.jpg&part=orig", method="POST")
    check(pd(a.get("status", "")) == b"200 OK" and b'"bytes":600000' in pd(a.get("body", ""))
          and b'"queued":false' in pd(a.get("body", "")),
          "a 600 kB orig answers §6's written document with its own count")
    check(f.read("images/album_app/big.jpg") == f.jbytes(600000),
          "600 kB in 1460-byte pieces lands byte-identical (§2.8)")
    check(int(a.get("nwrite")) == 19 and int(a.get("note")) >= 19 and a.get("wmax") == "32768",
          "nineteen writes, each after a note_write and each at most 32768 bytes (got %s/%s/%s)"
          % (a.get("nwrite"), a.get("note"), a.get("wmax")))
    check(a.get("pagecards") == "19",
          "the upload's body loop renews the page's lease once per write piece, four hundred "
          "recvs between them do not (ruling 28 revised; got %s for 19 writes)"
          % a.get("pagecards"))
    check(a.get("req") == "0" and a.get("viol") == "0" and a.get("maxdepth") == "1",
          "part=orig queued nothing, and four hundred recvs never once rode inside a hold")
    check(not f.exists("images/album_app/.up/orig.tmp"), "and the temp is gone behind it")

    # the name twice and the part wrong in every shape §8 names, all before any card work.
    for q, why in (
            ("part=orig", b"name is missing"),
            ("name=a.tmp.jpg&part=orig", b"an upload name ends .jpg or .jpeg and holds no .tmp"),
            ("name=a.png&part=orig", b"an upload name ends .jpg or .jpeg and holds no .tmp"),
            ("name=a.jpg", b"part must be orig, preview or crop"),
            ("name=a.jpg&part=ORIG", b"part must be orig, preview or crop"),
            ("name=a.jpg&part=origx", b"part must be orig, preview or crop"),
            ("name=a.jpg&part=orig&part=preview", b"part must be orig, preview or crop"),
    ):
        f.reset()
        f.knob("clen=8")
        f.jpeg(8)
        a = f.call(URIS["add"], q, method="POST")
        check(pd(a.get("status", "")) == b"400 Bad Request" and why in pd(a.get("body", ""))
              and a.get("nwrite") == "0" and a.get("nmkdir") == "0" and a.get("holds") == "0"
              and a.get("nrecv") == "1" and a.get("nabort") == "0",
              "add's %s is answered before a folder made, then the short body drains (item 7)"
              % why.decode())

    # a double-escaped name is one decode deep and a legal FAT name, never a path (§8).
    f.reset()
    f.jpeg(8)
    f.knob("clen=8")
    a = f.call(URIS["add"], "name=a%252Fb.jpg&part=orig", method="POST")
    check(pd(a.get("status", "")) == b"200 OK" and b'"name":"a%2Fb.jpg"' in pd(a.get("body", ""))
          and pd(a.get("rn", "")) == b"orig.tmp>a%2Fb.jpg"
          and f.read("images/album_app/a%2Fb.jpg") == f.jbytes(8),
          "a%%252F decodes once to a literal `a%2Fb.jpg`: written as one name, not a directory")

    # gal8 (owner 2026-11-20): an upload names its album, `<album>/<name>`, and lands in it.
    f.reset()
    f.mkd("images/album_app/Timi")
    f.jpeg(8)
    f.knob("clen=8")
    a = f.call(URIS["add"], "name=Timi%2Fa.jpg&part=orig", method="POST")
    check(pd(a.get("status", "")) == b"200 OK" and b'"name":"Timi/a.jpg"' in pd(a.get("body", ""))
          and f.read("images/album_app/Timi/a.jpg") == f.jbytes(8)
          and not f.exists("images/album_app/a.jpg"),
          "an upload to Timi/a.jpg is filed straight into the album, not the root")
    check(b'"key":"%s"' % f.key("Timi/a.jpg", 8).encode() in pd(a.get("body", "")),
          "and keyed by its display path, the key the walk will give it")
    check(a.get("noted") == "1" and pd(a.get("notedname", "")) == b"Timi/a.jpg 8"
          and a.get("req") == "0" and a.get("viol") == "0",
          "the landed original is listed at once (note_added, its path and size), with no "
          "conversion queued and no card lock held")
    f.reset()
    f.mkd("images/album_app/Timi")
    f.jpeg(8)
    f.knob("clen=8")
    a = f.call(URIS["add"], "name=timi%2Fb.jpg&part=orig", method="POST")
    check(pd(a.get("status", "")) == b"200 OK" and b'"name":"Timi/b.jpg"' in pd(a.get("body", ""))
          and b'"key":"%s"' % f.key("Timi/b.jpg", 8).encode() in pd(a.get("body", "")),
          "an album named in another case is filed, named and keyed in the card's own spelling")
    f.reset()
    f.jpeg(8)
    f.knob("clen=8")
    a = f.call(URIS["add"], "name=Nope%2Fa.jpg&part=orig", method="POST")
    check(pd(a.get("status", "")) == b"404 Not Found"
          and pd(a.get("body", "")) == b'{"error":"no such album"}'
          and a.get("nwrite") == "0" and not f.exists("images/album_app/Nope"),
          "an album the card does not hold is 404 no such album: nothing written, no folder made")
    check(a.get("noted") == "0", "and nothing is listed for it")
    f.reset()
    f.file("images/album_app/a.jpg", 300)
    f.jpeg(8)
    f.knob("clen=8")
    a = f.call(URIS["add"], "name=a.jpg&part=preview", method="POST")
    check(pd(a.get("status", "")) == b"200 OK" and a.get("noted") == "0",
          "a preview part lists nothing: only the original's landing does")

    # the body gate, with the part's own cap in the number (§6).
    for knob, code, body, nrecv, nabort in (
            ("clen=0", b"411 Length Required",
             b'{"error":"a body needs a Content-Length; chunked bodies are refused"}', "0", "0"),
            ("clen=0 te=1", b"411 Length Required",
             b'{"error":"a body needs a Content-Length; chunked bodies are refused"}', "0", "0"),
            ("clen=40 te=1", b"411 Length Required",
             b'{"error":"a body needs a Content-Length; chunked bodies are refused"}', "1", "0"),
            ("clen=65536 te=1", b"411 Length Required",
             b'{"error":"a body needs a Content-Length; chunked bodies are refused"}', "1", "0"),
            ("clen=65537 te=1", b"411 Length Required",
             b'{"error":"a body needs a Content-Length; chunked bodies are refused"}', "0", "1"),
            ("clen=20000000", b"413 Payload Too Large",
             b'{"error":"too large","max":16777216}', "0", "1"),
    ):
        f.reset()
        f.knob(knob)
        a = f.call(URIS["add"], "name=a.jpg&part=orig", method="POST")
        check(pd(a.get("status", "")) == code and pd(a.get("body", "")) == body
              and a.get("nwrite") == "0" and a.get("nmkdir") == "0" and a.get("holds") == "0"
              and a.get("nrecv") == nrecv and a.get("nabort") == nabort,
              "add's body gate is §6's (%s): nothing opened, and item 7's drain rule decides "
              "the pipe (%s recv, %s abort)" % (knob, nrecv, nabort))
    for part, cap in (("preview", 524288), ("crop", 262144)):
        f.reset()
        f.knob("clen=%d" % (cap + 1))
        a = f.call(URIS["add"], "name=a.jpg&part=%s" % part, method="POST")
        check(pd(a.get("status", "")) == b"413 Payload Too Large"
              and pd(a.get("body", "")) == ('{"error":"too large","max":%d}' % cap).encode(),
              "part=%s carries its own cap in the 413 (§6)" % part)

    # the card gate, with the temp's folder still untouched.
    for knob in ("mounted=0", "ensure=-1", "jobs=1", "theme=1", "wrefuse=1"):
        f.reset()
        f.knob(knob + " clen=40")
        f.jpeg(40)
        a = f.call(URIS["add"], "name=a.jpg&part=orig", method="POST")
        check(pd(a.get("status", "")) == b"503 Service Unavailable" and a.get("nmkdir") == "0"
              and a.get("nunlink") == "0" and a.get("nrecv") == "1" and a.get("holds") == "0",
              "add with %s: §6's 503, no lock, no folder, and the promised body drains after it"
              % knob)

    # a refusal made inside a helper (gal_name, gal_card_gate, gal_query answer false/NULL) must
    # still end the request with ESP_FAIL once it cut the connection: only a non-OK return stops
    # httpd_req_delete from reading the rest of a 16 MB body after the reset (httpd_sess_process)
    for q, knob, code in (("name=..&part=orig", "clen=70000", b"400 Bad Request"),
                          ("name=a.jpg&part=orig", "mounted=0 clen=70000", b"503 Service Unavailable")):
        f.reset()
        f.knob(knob)
        a = f.call(URIS["add"], q, method="POST")
        check(pd(a.get("status", "")) == code and a.get("nabort") == "1" and a.get("rc") == "-1",
              "add's helper refusal (%s, %s) over the drain threshold cuts AND returns ESP_FAIL"
              % (q.split("&")[0], knob))
    f.reset()
    f.knob("clen=40")
    a = f.call(URIS["add"], "name=..&part=orig", method="POST")
    check(a.get("nabort") == "0" and a.get("rc") == "0",
          "the same helper refusal with a short body drains and returns ESP_OK")

    # usb-write-lock, revised (owner ruling 2026-11-19): an upload is one declared write for
    # the whole request; the disk press that would reboot over it is refused, and a card that
    # refuses the begin — busy copying, or claimed to the computer — answers 503 here.
    f.reset()
    f.jpeg(40)
    f.knob("clen=40 piece=16")
    a = f.call(URIS["add"], "name=probe.jpg&part=orig", method="POST")
    check(pd(a.get("status", "")) == b"200 OK" and a.get("wpeak") == "1" and a.get("wopen") == "0"
          and a.get("wbad") == "0",
          "add holds one declared write while it lands, and gives it back (usb-write-lock)")
    for q, knob, what in (("name=..&part=orig", "clen=40", "a bad name"),
                          ("name=a.jpg&part=orig", "wrefuse=1 clen=40", "the busy card"),
                          ("name=a.jpg&part=orig", "clen=70000 te=1", "the body gate's cut")):
        f.reset()
        f.knob(knob)
        a = f.call(URIS["add"], q, method="POST")
        check(a.get("wopen") == "0" and a.get("wbad") == "0",
              "add refused by %s still gives its declared write back" % what)
    f.reset()
    f.jpeg(40)
    f.knob("clen=40 wrefuse=1")
    a = f.call(URIS["add"], "name=probe.jpg&part=orig", method="POST")
    check(pd(a.get("status", "")) == b"503 Service Unavailable"
          and pd(a.get("body", "")) == b'{"error":"the card is busy","retry":"later"}'
          and a.get("opens") == "0" and a.get("nmkdir") == "0" and a.get("wopen") == "0",
          "a card that refuses the declared write answers the gate's own busy 503, nothing opened")

    # the room floor: free must cover the body plus the worker's 8 MiB (§7.5).
    f.reset()
    f.jpeg(40)
    f.knob("clen=40 free=8388648")
    a = f.call(URIS["add"], "name=a.jpg&part=orig", method="POST")
    check(pd(a.get("status", "")) == b"200 OK" and a.get("nmkdir") == "4",
          "free one byte over the floor (40 + 8 MiB) is room enough")
    f.reset()
    f.jpeg(40)
    f.knob("clen=40 free=8388647")
    a = f.call(URIS["add"], "name=a.jpg&part=orig", method="POST")
    check(pd(a.get("status", "")) == b"507 Insufficient Storage"
          and pd(a.get("body", "")) == b'{"error":"the card has no room for that"}'
          and a.get("nmkdir") == "0" and a.get("nwrite") == "0",
          "free one byte under the floor is 507, before any folder or temp (§7.5)")

    # the body that never arrives, in all three shapes: temp gone, target byte-identical.
    for knob, why in (("clen=40 piece=16 stopat=1", "closed mid-body"),
                      ("clen=40 piece=16 recvrc=-1", "recv failed"),
                      ("clen=40 piece=16 recvrc=-3", "recv timed out")):
        f.reset()
        f.file("images/album_app/keep.jpg", 77)
        f.jpeg(40)
        f.knob(knob)
        a = f.call(URIS["add"], "name=keep.jpg&part=preview", method="POST")
        check(pd(a.get("status", "")) == b"400 Bad Request"
              and pd(a.get("body", "")) == b'{"error":"upload aborted by client"}'
              and a.get("nwrite") == "0" and a.get("nrename") == "0"
              and pd(a.get("un", "")).count(b"preview.tmp") == 2 and a.get("viol") == "0",
              "an upload %s is 400 aborted, the temp gone, nothing renamed (§8)" % why)
        check(f.read("images/album_app/keep.jpg") == pat(77),
              "and the (c) that stood there is byte-identical")

    # the body that stops before the first byte: the same 400, the same clean-up.
    f.reset()
    f.jpeg(40)
    f.knob("clen=40 stopat=0")
    a = f.call(URIS["add"], "name=zero.jpg&part=orig", method="POST")
    check(pd(a.get("status", "")) == b"400 Bad Request"
          and pd(a.get("body", "")) == b'{"error":"upload aborted by client"}'
          and a.get("nwrite") == "0" and a.get("nrecv") == "2"
          and pd(a.get("un", "")) == b"orig.tmp,orig.tmp",
          "a body that stops at zero bytes is 400 aborted with the temp gone (§8)")

    # ENOSPC on the *second* piece, after a whole piece was already on the card.
    f.reset()
    f.jpeg(40000)
    f.knob("clen=40000 piece=1460 wat=2 werr=28")
    a = f.call(URIS["add"], "name=two.jpg&part=orig", method="POST")
    check(pd(a.get("status", "")) == b"507 Insufficient Storage"
          and pd(a.get("body", "")) == b'{"error":"the card filled up"}'
          and a.get("nwrite") == "2" and a.get("nrename") == "0"
          and pd(a.get("un", "")).count(b"orig.tmp") == 2
          and not f.exists("images/album_app/two.jpg"),
          "the card filling on the second write is 507, the temp gone, the first piece not filed (§8)")

    # a body that is not a JPEG: 415, and not one byte written.
    f.reset()
    f.body("GIF89a" + "x" * 34)
    f.knob("clen=40")
    a = f.call(URIS["add"], "name=bad.jpg&part=orig", method="POST")
    check(pd(a.get("status", "")) == b"415 Unsupported Media Type"
          and pd(a.get("body", "")) == b'{"error":"not a JPEG"}' and a.get("nwrite") == "0"
          and a.get("wmax") == "0" and pd(a.get("un", "")) == b"orig.tmp,orig.tmp",
          "not a JPEG is 415 with nothing written and the temp gone (§7.7)")
    f.reset()
    f.body("\xff\xd8")
    f.knob("clen=2")
    a = f.call(URIS["add"], "name=short.jpg&part=orig", method="POST")
    check(pd(a.get("status", "")) == b"415 Unsupported Media Type"
          and pd(a.get("body", "")) == b'{"error":"not a JPEG"}' and a.get("nwrite") == "0",
          "a two-byte body never fills the head's three: 415, and not one byte written (§7.7)")


    # the card refusing, wherever it can: §8's 507 / 507 / 500, the temp gone, the name unfiled.
    for knob, code, why, temp_gone in (
            ("clen=40 openrc=-1 openerr=28", b"507 Insufficient Storage", "the card full at open",
             b'{"error":"the card has no room for that"}'),
            ("clen=40 openrc=-1 openerr=5", b"500 Internal Server Error", "open refusing",
             b'{"error":"the card refused the write"}'),
            ("clen=40 wat=1 werr=28", b"507 Insufficient Storage", "ENOSPC mid-body",
             b'{"error":"the card filled up"}'),
            ("clen=40 wat=1 werr=5", b"500 Internal Server Error", "a write that only fails",
             b'{"error":"the card refused the write"}'),
            ("clen=40 rnrc=5", b"500 Internal Server Error", "a rename the card refuses",
             b'{"error":"the card refused the write"}'),
    ):
        f.reset()
        f.jpeg(40)
        f.knob(knob)
        a = f.call(URIS["add"], "name=ref.jpg&part=orig", method="POST")
        check(pd(a.get("status", "")) == code and pd(a.get("body", "")) == temp_gone
              and b"ref.jpg" not in pd(a.get("rn", ""))
              and b"orig.tmp" in pd(a.get("un", ""))
              and not f.exists("images/album_app/ref.jpg") and a.get("viol") == "0"
              and not os.path.exists(os.path.join(f.root(), "images/album_app/.up/orig.tmp")),
              "add with %s: %s, no name filed and no temp left standing (§8)"
              % (why, code.decode().split()[0]))

    # no PSRAM for the block: the temp it had opened is closed and removed, §6's answer.
    f.reset()
    f.jpeg(40)
    f.knob("clen=40 nomem=1")
    a = f.call(URIS["add"], "name=mem.jpg&part=orig", method="POST")
    check(pd(a.get("status", "")) == b"503 Service Unavailable"
          and pd(a.get("body", "")) == b'{"error":"out of memory"}'
          and pd(a.get("un", "")) == b"orig.tmp,orig.tmp" and a.get("viol") == "0"
          and a.get("depth") == "0",
          "no PSRAM is 503 out of memory, with the temp closed and unlinked in one hold")

    # the USB window: the host files the name from inside the last write(). §7.8's re-stat catches.
    f.reset()
    f.jpeg(40)
    f.knob("clen=40")
    f.race("race.jpg", 1)
    a = f.call(URIS["add"], "name=race.jpg&part=orig", method="POST")
    check(pd(a.get("status", "")) == b"409 Conflict"
          and pd(a.get("body", "")) == b'{"error":"a photo by that name is already on the card"}'
          and a.get("nrename") == "0" and pd(a.get("un", "")) == b"orig.tmp,orig.tmp"
          and f.read("images/album_app/race.jpg") == b"0123456789",
          "a USB host that wins the race keeps its own file and gets the 409, the temp dropped")

    # preview and crop of a photo that is not there, and of one that is: §6's two answers.
    f.reset()
    f.jpeg(30)
    f.knob("clen=30")
    a = f.call(URIS["add"], "name=gone.jpg&part=preview", method="POST")
    check(pd(a.get("status", "")) == b"404 Not Found"
          and pd(a.get("body", "")) == b'{"error":"no photo by that name: send part=orig first"}'
          and a.get("nmkdir") == "0" and a.get("nwrite") == "0",
          "part=preview with no original is 404 before the temp exists (§7.4)")
    f.reset()
    f.file("images/album_app/p.jpg", 444)
    kp = f.key("p.jpg", 444)
    f.jpeg(444)
    f.knob("clen=444 piece=100000")
    a = f.call(URIS["add"], "name=p.jpg&part=preview", method="POST")
    check(pd(a.get("rn", "")) == ("preview.tmp>%s.jpg" % kp).encode()
          and pd(a.get("un", "")) == b"preview.tmp," + kp.encode() + b".jpg"
          and pd(a.get("whead", "")) == b"FFD8FF",
          "the preview's key comes from the original's stat, and FAT's no-replace unlink goes first")
    check(f.read("images/album_app/.cache/%s.jpg" % kp) == f.jbytes(444),
          "and the file is where the preview route will look for it")
    f.jpeg(100)
    f.knob("clen=100")
    a = f.call(URIS["add"], "name=p.jpg&part=crop", method="POST")
    check(pd(a.get("rn", "")) == ("crop.tmp>%s.crop.jpg" % kp).encode()
          and a.get("req") == "1" and pd(a.get("reqname", "")) == b"p.jpg"
          and b'"queued":true' in pd(a.get("body", "")),
          "part=crop is the only part that queues (b): the page's last part is the trigger")
    f.knob("reqrc=257 clen=100")
    f.jpeg(100)
    a = f.call(URIS["add"], "name=p.jpg&part=crop", method="POST")
    check(pd(a.get("status", "")) == b"200 OK" and b'"queued":false' in pd(a.get("body", "")),
          "a full queue does not undo the write: 200 written, queued false")

    # a preview that replaces the cache file the worker already wrote: unlink, then rename (§7.8).
    f.file("images/album_app/.cache/%s.jpg" % kp, 9)
    f.jpeg(64)
    f.knob("clen=64")
    a = f.call(URIS["add"], "name=p.jpg&part=preview", method="POST")
    check(pd(a.get("status", "")) == b"200 OK"
          and pd(a.get("un", "")).count(kp.encode() + b".jpg") == 1
          and f.read("images/album_app/.cache/%s.jpg" % kp) == f.jbytes(64),
          "a second preview replaces the worker's file: the unlink comes first, then the rename")

    # two pages, interleaved part by part: every part under its own photo's key (§8).
    f.reset()
    for name, size in (("a.jpg", 400), ("b.jpg", 300)):
        f.jpeg(size)
        f.knob("clen=%d" % size)
        f.call(URIS["add"], "name=%s&part=orig" % name, method="POST")
    ka, kb = f.key("a.jpg", 400), f.key("b.jpg", 300)
    for name, size, want in (("a.jpg", 240, ka), ("b.jpg", 220, kb),
                             ("a.jpg", 180, ka), ("b.jpg", 160, kb)):
        part = "preview" if size > 200 else "crop"
        f.jpeg(size)
        f.knob("clen=%d" % size)
        a = f.call(URIS["add"], "name=%s&part=%s" % (name, part), method="POST")
        suffix = ".jpg" if part == "preview" else ".crop.jpg"
        tmp = "preview.tmp" if part == "preview" else "crop.tmp"
        check(pd(a.get("rn", "")) == ("%s>%s%s" % (tmp, want, suffix)).encode(),
              "%s of %s lands under %s, not under its own byte count (§8's interleaving)"
              % (part, name, want))
    check(a.get("viol") == "0" and a.get("maxdepth") == "1",
          "and the whole interleaving broke no lock rule")


def ck_httpx6(f):
    """§7's crop POST: the body's grammar through the route, the size rule, the save's answers."""
    body = '{"size":444,"cx":0.5,"cy":0.25,"zoom":1.5,"rot":1}'
    f.reset()
    f.file("images/album_app/p.jpg", 444)
    f.body(body)
    f.knob("clen=%d" % len(body))
    a = f.call(URIS["crop"], "name=p.jpg", method="POST")
    check(pd(a.get("status", "")) == b"200 OK"
          and pd(a.get("body", "")) == b'{"state":"saved","name":"p.jpg","crop":{"cx":0.5,'
                                        b'"cy":0.25,"zoom":1.5,"rot":1},"queued":true}',
          "crop answers 200 with the geometry it saved, as the floats it stored (§6)")
    check(pd(a.get("log", "")) == b"cs(p.jpg,2000) req(p.jpg) ",
          "crop_save at 2000 ms, then the queue, for the query's name (§7)")
    check(a.get("holds") == "1" and a.get("ncard") == "1" and a.get("viol") == "0",
          "the route's one card call is the stat that judges the size")

    ab = '{"size":444,"auto":true}'
    f.reset()
    f.file("images/album_app/p.jpg", 444)
    f.body(ab)
    f.knob("clen=%d" % len(ab))
    a = f.call(URIS["crop"], "name=p.jpg", method="POST")
    check(pd(a.get("body", "")) == b'{"state":"saved","name":"p.jpg","crop":"auto","queued":true}'
          and pd(a.get("log", "")) == b"cs(p.jpg:null,2000) req(p.jpg) ",
          "auto clears the crop: NULL to crop_save, \"auto\" in the answer (§7)")

    # §8's hostile bodies, each answered by gal_crop_body's own words, before the card gate.
    for cb, want in (
            ('{"size":444,"cx":1e999,"cy":0.5,"zoom":1,"rot":0}', b'"error":"bad value","field":"cx"'),
            ('{"size":444,"cx":1e308,"cy":0.5,"zoom":1,"rot":0}', b'"error":"bad value","field":"cx"'),
            ('{"size":444,"cx":-1,"cy":0.5,"zoom":1,"rot":0}', b'"error":"bad value","field":"cx"'),
            ('{"size":444,"cx":NaN,"cy":0.5,"zoom":1,"rot":0}', b'"error":"the body is not JSON"'),
            ('{"size":444,"cx":"0.5","cy":0.5,"zoom":1,"rot":0}', b'"error":"bad value","field":"cx"'),
            ('{"size":444,"cx":0.5,"cy":0.5,"zoom":1}', b'"error":"missing field","field":"rot"'),
            ('{"size":444,"cx":0.5,"cy":0.5,"zoom":1,"rot":0,"x":1}',
             b'"error":"unknown field","field":"x"'),
            ('{"size":444,"auto":true,"cx":0.5,"cy":0.5,"zoom":1,"rot":0}',
             b'"error":"unknown field","field":"auto"'),
            ('{"size":444,"size":444,"cx":0.5,"cy":0.5,"zoom":1,"rot":0}',
             b'"error":"duplicate field","field":"size"'),
            ('[1]', b'"error":"the body is not an object"'),
            ('not json', b'"error":"the body is not JSON"'),
            ('{}x', b'"error":"the body is not JSON"'),
            (b'{"size":444,"cx":0.5,"cy":0.5,"zoom":1,"rot":0,"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
             b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
             b'aaaa":1}', b'"error":"unknown field","field":"'),
    ):
        f.reset()
        f.file("images/album_app/p.jpg", 444)
        f.body(cb)
        f.knob("clen=%d" % len(cb))
        a = f.call(URIS["crop"], "name=p.jpg", method="POST")
        check(pd(a.get("status", "")) == b"400 Bad Request" and want in pd(a.get("body", ""))
              and a.get("cs") == "0" and a.get("holds") == "0" and a.get("viol") == "0",
              "crop's body rule is gal_crop_body's, verbatim through the route: %s"
              % want.decode())

    big = '{"size":444,"cx":0.5,"cy":0.5,"zoom":1,"rot":0' + " " * 300 + '}'
    f.reset()
    f.file("images/album_app/p.jpg", 444)
    f.body(big)
    f.knob("clen=%d" % len(big))
    a = f.call(URIS["crop"], "name=p.jpg", method="POST")
    check(pd(a.get("status", "")) == b"413 Payload Too Large"
          and pd(a.get("body", "")) == b'{"error":"too large","max":256}' and a.get("nrecv") == "1",
          "a crop body over GAL_CROP_BODY_MAX is 413 with max 256, and is never read (§6)")
    f.knob("clen=0")
    a = f.call(URIS["crop"], "name=p.jpg", method="POST")
    check(pd(a.get("status", "")) == b"411 Length Required", "an absent length is 411 like add's")

    # the card's answers, in §7's order and §6's words.
    body = '{"size":444,"cx":0.5,"cy":0.25,"zoom":1.5,"rot":1}'
    f.reset()
    f.body(body)
    f.knob("clen=%d" % len(body))
    a = f.call(URIS["crop"], "name=gone.jpg", method="POST")
    check(pd(a.get("status", "")) == b"404 Not Found"
          and pd(a.get("body", "")) == b'{"error":"no photo by that name"}'
          and a.get("holds") == "1" and a.get("cs") == "0",
          "crop for a name with no original is the shared 404, before any save (§7)")
    f.reset()
    f.file("images/album_app/p.jpg", 444)
    short = '{"size":9,"cx":0.5,"cy":0.5,"zoom":1,"rot":0}'
    f.body(short)
    f.knob("clen=%d" % len(short))
    a = f.call(URIS["crop"], "name=p.jpg", method="POST")
    check(pd(a.get("status", "")) == b"409 Conflict"
          and pd(a.get("body", "")) == b'{"error":"the photo changed: reload the list"}'
          and a.get("cs") == "0" and a.get("req") == "0",
          "a body size that is not the file's is 409 and saves nothing (§8)")
    for csv, code, want in (
            (260, b"507 Insufficient Storage", b'{"error":"crops.json is full"}'),
            (263, b"503 Service Unavailable", b'{"error":"the card is busy","retry":"later"}'),
            (259, b"503 Service Unavailable", b'{"error":"no card","card":"none"}'),
            (257, b"503 Service Unavailable", b'{"error":"out of memory"}'),
            (-1, b"500 Internal Server Error", b'{"error":"the card refused the write"}'),
    ):
        f.reset()
        f.file("images/album_app/p.jpg", 444)
        f.body(body)
        f.knob("clen=%d csv=%d" % (len(body), csv))
        a = f.call(URIS["crop"], "name=p.jpg", method="POST")
        check(pd(a.get("status", "")) == code and pd(a.get("body", "")) == want
              and a.get("req") == "0",
              "crop_save's %s is §7's answer, and it queues nothing after a failed save"
              % code.decode())
    f.reset()
    f.file("images/album_app/p.jpg", 444)
    f.body(body)
    f.knob("clen=%d reqrc=257" % len(body))
    a = f.call(URIS["crop"], "name=p.jpg", method="POST")
    check(pd(a.get("status", "")) == b"200 OK" and b'"queued":false' in pd(a.get("body", "")),
          "the row saved and the queue was full: 200 saved, queued false")
    f.reset()
    f.file("images/album_app/p.jpg", 444)
    f.body(body)
    f.knob("clen=%d piece=8" % len(body))
    a = f.call(URIS["crop"], "name=p.jpg", method="POST")
    check(pd(a.get("status", "")) == b"200 OK" and int(a.get("nrecv")) >= 5,
          "a crop body that arrives in many pieces is still read whole (§7.7's rule for crop too)")
    f.reset()
    f.file("images/album_app/p.jpg", 444)
    f.body(body)
    f.knob("clen=%d piece=8 stopat=1" % len(body))
    a = f.call(URIS["crop"], "name=p.jpg", method="POST")
    check(pd(a.get("status", "")) == b"400 Bad Request"
          and pd(a.get("body", "")) == b'{"error":"upload aborted by client"}'
          and a.get("holds") == "0" and a.get("cs") == "0",
          "a crop body that stops short is the same 400 aborted, with no card call at all")


def ck_httpx7(f):
    """§6's delete: its own files and only its own, in the order a stale row makes safe."""
    f.reset()
    f.file("images/album_app/d.jpg", 300)
    k = f.key("d.jpg", 300)
    for e in (".disc", ".peek", ".th", ".jpg"):   # no .crop.jpg: it was never made, is not counted
        f.file("images/album_app/.cache/%s%s" % (k, e), 8)
    ksib = f.key("d.jpgx", 77)                                # a photo whose name is ours + a suffix
    knbr = k[:11] + ("0" if k[11] != "0" else "1")            # a key sharing our first 11 hex digits
    f.file("images/album_app/d.jpgx", 77)
    for e in (".disc", ".th", ".jpg", ".crop.jpg"):
        f.file("images/album_app/.cache/%s%s" % (ksib, e), 8)
        f.file("images/album_app/.cache/%s%s" % (knbr, e), 8)
    f.row("d.jpg", 300)
    a = f.call(URIS["delete"], "name=d.jpg", method="POST")
    check(pd(a.get("status", "")) == b"200 OK"
          and pd(a.get("body", "")) == b'{"state":"deleted","name":"d.jpg","files":5}',
          "delete counts the files that actually went, not the unlinks it tried: %s"
          % pd(a.get("body", ""))[:90])
    check(pd(a.get("log", "")) == (b"q(d.jpg,3000) u(d.jpg) u(%s.disc) u(%s.peek) u(%s.th) "
                                   b"u(%s.jpg) u(%s.crop.jpg) cs(d.jpg:null,2000) iv rs "
                                   % (k.encode(), k.encode(), k.encode(), k.encode(), k.encode())),
          "quiesce, the original, the key's five cache files, the crop row, invalidate, resume")
    check(a.get("nunlink") == "6" and a.get("holds") == "7" and a.get("ncard") == "7",
          "six unlink attempts, each in its own hold, and not one file of another key")
    check(ksib.encode() not in pd(a.get("un", "")) and knbr.encode() not in pd(a.get("un", "")),
          "the suffix-name's four files and the 11-digit-prefix key's four all stand (§8)")
    check(f.exists("images/album_app/d.jpgx")
          and all(f.exists("images/album_app/.cache/%s%s" % (kk, e))
                  for kk in (ksib, knbr) for e in (".disc", ".th", ".jpg", ".crop.jpg")),
          "and they are still on the card afterwards, every one of the eight")
    check(a.get("quies") == "1" and pd(a.get("qname", "")) == b"d.jpg" and a.get("resume") == "1"
          and a.get("inval") == "1" and a.get("viol") == "0",
          "the worker's photo is quiesced by name and resumed, the index invalidated once")
    check(not f.exists("images/album_app/d.jpg"), "the original is off the card")

    # a served index that still names an older key: its four files go too, and no more.
    f.reset()
    f.file("images/album_app/e.jpg", 300)
    now, stale = f.key("e.jpg", 300), f.key("e.jpg", 111)
    for kk in (now, stale):
        for e in (".disc", ".peek", ".th", ".jpg", ".crop.jpg"):
            f.file("images/album_app/.cache/%s%s" % (kk, e), 8)
    f.row("e.jpg", 111)                                        # the index lies about the size
    a = f.call(URIS["delete"], "name=e.jpg", method="POST")
    check(pd(a.get("body", "")) == b'{"state":"deleted","name":"e.jpg","files":11}',
          "the stale row's key's files go as well: six plus five (§7)")
    check(pd(a.get("un", "")).count(stale.encode()) == 5, "and exactly the old key's five, by the row")
    check(not f.exists("images/album_app/.cache/%s.peek" % stale)
          and not f.exists("images/album_app/.cache/%s.peek" % now),
          "no quick look survives the photo it was cut from, current key or superseded one")

    # a crop row that will not clear is the log's business, not the answer's.
    f.reset()
    f.file("images/album_app/d.jpg", 300)
    f.row("d.jpg", 300)
    f.knob("csv=263")
    a = f.call(URIS["delete"], "name=d.jpg", method="POST")
    check(pd(a.get("status", "")) == b"200 OK" and a.get("resume") == "1" and a.get("inval") == "1",
          "crop_save failing after the files went is still 200 deleted, still resumed (§7)")

    # the two answers §8 names for a delete that cannot run at all.
    f.reset()
    a = f.call(URIS["delete"], "name=gone.jpg", method="POST")
    check(pd(a.get("status", "")) == b"404 Not Found"
          and pd(a.get("body", "")) == b'{"error":"no photo by that name"}'
          and a.get("inval") == "1" and a.get("nunlink") == "0" and a.get("quies") == "0"
          and a.get("holds") == "1",
          "delete of a name not on the card is 404 with the index invalidated anyway (§8)")
    f.reset()
    f.file("images/album_app/d.jpg", 300)
    f.knob("qrc=263")
    a = f.call(URIS["delete"], "name=d.jpg", method="POST")
    check(pd(a.get("status", "")) == b"503 Service Unavailable"
          and pd(a.get("body", "")) ==
              b'{"error":"the gallery is busy with that photo","retry":"later"}'
          and a.get("nunlink") == "0" and a.get("resume") == "1" and a.get("inval") == "0"
          and f.exists("images/album_app/d.jpg"),
          "quiesce timing out is 503, nothing removed, the worker resumed (§8)")
    for knob in ("mounted=0", "ensure=-1", "jobs=1", "theme=1"):
        f.reset()
        f.file("images/album_app/d.jpg", 300)
        f.knob(knob)
        a = f.call(URIS["delete"], "name=d.jpg", method="POST")
        check(pd(a.get("status", "")) == b"503 Service Unavailable" and a.get("holds") == "0"
              and a.get("quies") == "0" and a.get("nunlink") == "0",
              "delete with %s never quiesces, locks or touches a file" % knob)
    for q, why in (("name=a%2Fb%2Fc.jpg", b"not a photo name"), ("name=a%zzb.jpg", b"bad %-escape"),
                   ("name=d.jpg&name=e.jpg", b"more than once"), ("", b"name is missing")):
        f.reset()
        f.file("images/album_app/d.jpg", 300)
        a = f.call(URIS["delete"], q, method="POST")
        check(pd(a.get("status", "")) == b"400 Bad Request" and why in pd(a.get("body", ""))
              and a.get("holds") == "0" and a.get("quies") == "0",
              "delete judges its name before the gate: %s" % why.decode())



def ck_httpx10(f):
    """gal3-7: the routes that name an EXISTING photo speak the index's spelling of it. FAT
    looks a name up without regard to ASCII case (ruling 20), so `IMG_1.JPG` opens `img_1.jpg`
    — and a key, a crops row, a hush or an answer built from the bytes handed names a photo the
    card does not hold. Every case below runs with fat=1, the fixture's own FAT lookup, so a
    route that skipped the door reaches the file and orphans its caches: the real bug, not a
    404 that would let it pass for correct."""
    def caches(k, *exts):
        for e in exts:
            f.file("images/album_app/.cache/%s%s" % (k, e), 8)

    # delete on the folded name: img_1.jpg's path, img_1.jpg's key's files, the answer's name.
    f.reset()
    f.knob("fat=1")
    f.file("images/album_app/img_1.jpg", 300)
    k = f.key("img_1.jpg", 300)
    caches(k, ".disc", ".th", ".jpg", ".crop.jpg")
    f.row("img_1.jpg", 300)
    a = f.call(URIS["delete"], "name=IMG_1.JPG", method="POST")
    check(pd(a.get("status", "")) == b"200 OK"
          and pd(a.get("body", "")) == b'{"state":"deleted","name":"img_1.jpg","files":5}',
          "delete of the folded name answers the row's spelling and counts its own files: %s"
          % pd(a.get("body", ""))[:90])
    check(pd(a.get("log", "")) == (b"q(img_1.jpg,3000) u(img_1.jpg) u(%s.disc) u(%s.peek) u(%s.th) "
                                   b"u(%s.jpg) u(%s.crop.jpg) cs(img_1.jpg:null,2000) iv rs "
                                   % (k.encode(), k.encode(), k.encode(), k.encode(), k.encode())),
          "the hush, the original, the five cache names the route works through and the crop row "
          "all speak img_1.jpg")
    check(a.get("nunlink") == "6" and a.get("quies") == "1"
          and pd(a.get("qname", "")) == b"img_1.jpg" and pd(a.get("csname", "")) == b"img_1.jpg"
          and a.get("inval") == "1" and a.get("resume") == "1" and a.get("viol") == "0",
          "the worker is hushed by the row's name and the cache it clears is the row's key's")
    check(not f.exists("images/album_app/img_1.jpg")
          and not any(f.exists("images/album_app/.cache/%s%s" % (k, e))
                      for e in (".disc", ".th", ".jpg", ".crop.jpg")),
          "nothing of the photo is left behind: no orphan .disc, .th, (c) or crop for a prune")

    # crop on the folded name: one row under img_2.jpg, one ask for img_2.jpg, one photo.
    f.reset()
    f.knob("fat=1")
    f.file("images/album_app/img_2.jpg", 444)
    f.row("img_2.jpg", 444)
    cb = '{"size":444,"cx":0.5,"cy":0.25,"zoom":1.5,"rot":1}'
    f.body(cb)
    f.knob("clen=%d" % len(cb))
    a = f.call(URIS["crop"], "name=IMG_2.JPG", method="POST")
    check(pd(a.get("status", "")) == b"200 OK"
          and pd(a.get("body", "")) == b'{"state":"saved","name":"img_2.jpg","crop":{"cx":0.5,'
                                        b'"cy":0.25,"zoom":1.5,"rot":1},"queued":true}',
          "crop on the folded name answers the row's spelling: %s" % pd(a.get("body", ""))[:110])
    check(pd(a.get("log", "")) == b"cs(img_2.jpg,2000) req(img_2.jpg) "
          and pd(a.get("csname", "")) == b"img_2.jpg" and pd(a.get("reqname", "")) == b"img_2.jpg",
          "the crops.json row and the queue both name img_2.jpg: the walk finds the file it "
          "already holds a row for, so no second row stands for one photo")

    # preview, cropjpg and orig on the folded name serve img_3.jpg's files.
    f.reset()
    f.knob("fat=1")
    f.file("images/album_app/img_3.jpg", 444)
    k3 = f.key("img_3.jpg", 444)
    f.file("images/album_app/.cache/%s.jpg" % k3, 900)
    f.file("images/album_app/.cache/%s.crop.jpg" % k3, 700)
    f.row("img_3.jpg", 444)
    for uri, what, size in ((URIS["preview"], "its (c)", 900), (URIS["cropjpg"], "its (d)", 700)):
        a = f.call(uri, "name=IMG_3.JPG")
        check(pd(a.get("status", "")) == b"200 OK" and pd(a.get("body", "")) == pat(size)
              and a.get("viol") == "0",
              "%s on the folded name streams %s of img_3.jpg, not a 404 for a key nobody holds"
              % (uri.rsplit("/", 1)[1], what))
    a = f.call(URIS["orig"], "name=IMG_3.JPG")
    check(pd(a.get("status", "")) == b"200 OK" and pd(a.get("body", "")) == pat(444)
          and pd(a.get("ctype", "")) == b"image/jpeg",
          "orig on the folded name is img_3.jpg's own bytes, typed by the row's extension")
    a = f.call(URIS["preview"], "name=img_3.jpg")
    check(pd(a.get("status", "")) == b"200 OK" and pd(a.get("body", "")) == pat(900),
          "the card's spelling is served as the folded one is: the door is a lookup, not a rewrite")

    # a name with no row — USB filed, never walked — proceeds as given, and deletes itself.
    f.reset()
    f.knob("fat=1")
    f.file("images/album_app/IMG_9.JPG", 300)
    k9 = f.key("IMG_9.JPG", 300)
    caches(k9, ".disc", ".th", ".jpg")
    f.row("other.jpg", 10)                              # an index that has run, and no row for it
    a = f.call(URIS["delete"], "name=IMG_9.JPG", method="POST")
    check(pd(a.get("status", "")) == b"200 OK"
          and pd(a.get("body", "")) == b'{"state":"deleted","name":"IMG_9.JPG","files":4}',
          "a photo the walk has not seen yet still deletes, under the spelling it was handed: %s"
          % pd(a.get("body", ""))[:90])
    check(pd(a.get("qname", "")) == b"IMG_9.JPG" and pd(a.get("csname", "")) == b"IMG_9.JPG"
          and not f.exists("images/album_app/IMG_9.JPG")
          and not any(f.exists("images/album_app/.cache/%s%s" % (k9, e))
                      for e in (".disc", ".th", ".jpg")),
          "a false answer changes nothing: the route proceeds with the name as it was given")

    # the documented limit, unchanged from today: a name with an accent is no photo name at all,
    # so it never reaches the door — FatFs folds É onto é, this fold does not, and the name rule
    # refuses the high bytes before either gets a look in.
    f.reset()
    f.knob("fat=1")
    acc = "été.jpg"
    f.file("images/album_app/" + acc, 444)
    for uri in (URIS["preview"], URIS["orig"], URIS["cropjpg"]):
        a = f.call(uri, "name=" + acc.replace("é", "É"))
        check(pd(a.get("status", "")) == b"400 Bad Request"
              and pd(a.get("body", "")) == b'{"error":"not a photo name"}' and a.get("holds") == "0",
              "%s with an accented name is the rule's own 400, before the gate and before any fold"
              % uri.rsplit("/", 1)[1])
    a = f.call(URIS["delete"], "name=" + acc.replace("é", "É"), method="POST")
    check(pd(a.get("status", "")) == b"400 Bad Request" and a.get("nunlink") == "0"
          and f.exists("images/album_app/" + acc),
          "and delete leaves the file standing: the non-ASCII limit is the name rule's, as today")

    # add is NOT canonicalised: it names a file not on the card yet, and §7.4's stat is FAT's
    # own, so a name the card holds in another case is the 409 it always was.
    f.reset()
    f.knob("fat=1")
    f.file("images/album_app/img_1.jpg", 300)
    f.row("img_1.jpg", 300)
    f.jpeg(40)
    f.knob("clen=40")
    a = f.call(URIS["add"], "name=IMG_1.JPG&part=orig", method="POST")
    check(pd(a.get("status", "")) == b"409 Conflict"
          and pd(a.get("body", "")) == b'{"error":"a photo by that name is already on the card"}'
          and a.get("nwrite") == "0" and a.get("nrename") == "0" and a.get("nmkdir") == "0"
          and a.get("holds") == "1" and pd(a.get("rn", "")) == b"",
          "add of the folded name over a file FAT opens is §7's 409, before a temp is made")
    check(f.read("images/album_app/img_1.jpg") == pat(300),
          "and the photo the card holds is untouched by the refused upload")

    # the key proves the same refusal's shape: part=preview on that name is keyed by the bytes the
    # page sent, because add never speaks the row's spelling.
    f.reset()
    f.knob("fat=1")
    f.file("images/album_app/img_5.jpg", 300)
    f.row("img_5.jpg", 300)
    f.jpeg(60)
    f.knob("clen=60")
    a = f.call(URIS["add"], "name=IMG_5.JPG&part=preview", method="POST")
    k5 = f.key("IMG_5.JPG", 300)
    check(pd(a.get("status", "")) == b"200 OK"
          and pd(a.get("body", "")) == (b'{"state":"written","name":"IMG_5.JPG","part":"preview",'
                                        b'"bytes":60,"key":"' + k5.encode() + b'","queued":false}'),
          "add's answer names the caller's bytes and keys them: canonicalising add would move an "
          "upload to a file the page did not name (%s)" % pd(a.get("body", ""))[:130])
    check(pd(a.get("rn", "")) == ("preview.tmp>%s.jpg" % k5).encode(),
          "and the temp lands under the key of the name as handed, exactly as it did before")

    # and with a row standing over no file at all, add still files the name it was given.
    f.reset()
    f.knob("fat=1")
    f.row("img_6.jpg", 300)                              # a stale row: the card's own file is gone
    f.jpeg(40)
    f.knob("clen=40")
    a = f.call(URIS["add"], "name=IMG_6.JPG&part=orig", method="POST")
    k6 = f.key("IMG_6.JPG", 40)
    check(pd(a.get("status", "")) == b"200 OK"
          and b'"name":"IMG_6.JPG"' in pd(a.get("body", "")) and k6.encode() in pd(a.get("body", ""))
          and pd(a.get("rn", "")) == b"orig.tmp>IMG_6.JPG"
          and f.exists("images/album_app/IMG_6.JPG"),
          "add files the name the page sent under a stale row, not the row's case: %s"
          % pd(a.get("body", ""))[:110])


EXTS5 = (".disc", ".peek", ".th", ".jpg", ".crop.jpg")
AB_ROUTES = ("album-create", "album-rename", "album-delete", "photo-move", "photo-copy")
PH = "images/album_app/"
CA = "images/album_app/.cache/"


def ab_call(f, route, obj=None, raw=None, clen=None):
    """one album route: the body as JSON (or raw bytes), its Content-Length declared."""
    import json
    data = raw if raw is not None else json.dumps(obj, ensure_ascii=False).encode()
    f.body(data)
    f.knob("clen=%d" % (len(data) if clen is None else clen))
    return f.call("/api/v1/apps/album_app/" + route, method="POST")


def ab_ok(a, body, why):
    check(pd(a.get("status", "")) == b"200 OK" and pd(a.get("body", "")) == body
          and a.get("viol") == "0" and a.get("depth") == "0" and a.get("wopen") == "0"
          and a.get("wpeak") == "1" and a.get("wbad") == "0" and a.get("req") == "0",
          "%s: 200 %s, every card call held, one declared write, no conversion asked (got %s %s)"
          % (why, body.decode(), pd(a.get("status", "")).decode(), pd(a.get("body", ""))[:120]))


def ab_no(a, status, words, why, untouched=True):
    """a refusal in the answers' shape; untouched: no index edit, no crops carry, no rename,
    no mkdir/rmdir — the card as it was, and the declared write closed again."""
    want = b'{"error":"' + words.encode() + b'"}'
    ok = (pd(a.get("status", "")).startswith(status.encode()) and pd(a.get("body", "")) == want
          and a.get("viol") == "0" and a.get("wopen") == "0" and a.get("wbad") == "0")
    if untouched:
        ok = ok and a.get("ie") == "0" and a.get("ncarry") == "0" and a.get("nmkdir") == "0" \
            and a.get("nrmdir") == "0"
    check(ok, "%s: %s %s (got %s %s)" % (why, status, words, pd(a.get("status", "")).decode(),
                                         pd(a.get("body", ""))[:100]))


def caches5(f, key, size=40, exts=EXTS5):
    for i, e in enumerate(exts):
        f.file(CA + key + e, size + i)


def cache_at(f, key, exts=EXTS5):
    return [e for e in exts if f.exists(CA + key + e)]


def ck_httpx12(f):
    """gal8-3: the five album routes. The body's grammar and the name rules first (nothing is
    touched); the card gate and the USB lock; each route's happy path watched on the card (files
    moved or copied, cache files under the new key byte for byte, the crops row and the index edit
    asked for, no conversion queued); every refusal the answers name; the mid-failure rule (undo,
    and un-cache where the undo itself is refused); the page lease per piece of a copy."""
    # ---- the doors: five POST rows; a GET of each is not a route.
    for r in AB_ROUTES:
        f.reset()
        a = f.call("/api/v1/apps/album_app/" + r)
        check(a.get("found") == "0", "%s answers POST only (a GET is not routed)" % r)

    # ---- the body: crop's gate and grammar, refused before any card call.
    bad_bodies = [
        (b'{"name":"T"', "a body that is not JSON"), (b'["T"]', "an array"),
        (b'{"name":"T","x":1}', "an unknown member"), (b'{"name":"T","name":"U"}', "a duplicate"),
        (b'{}', "a missing member"), (b'{"name":7}', "a member that is not a string"),
        (b'{"name":{"a":"b"}}', "a container"), (b'{"name":"T","from":""}', "a member this route does not take"),
        (b'{"name":"T"} x', "a tail after the object"),
        (b'{"name":"T"}\x00', "a NUL after the object"), (b'"T"', "a bare string"),
    ]
    for raw, why in bad_bodies:
        f.reset()
        a = ab_call(f, "album-create", raw=raw)
        ab_no(a, "400", "bad request", "album-create refuses %s" % why)
        check(a.get("holds") == "0" and a.get("quies") == "0",
              "…and never takes the card or the worker for it (%s)" % why)
    f.reset()
    a = ab_call(f, "photo-move", {"name": "p.jpg", "from": ""})
    ab_no(a, "400", "bad request", "photo-move with no `to` is a missing member")
    f.reset()
    a = ab_call(f, "album-rename", {"name": "A", "from": "A", "to": "B"})
    ab_no(a, "400", "bad request", "album-rename refuses a `name` it does not take")
    f.reset()
    f.knob("te=7")
    a = ab_call(f, "album-create", {"name": "T"})
    check(pd(a.get("status", "")) == b"411 Length Required" and a.get("holds") == "0"
          and a.get("wopen") == "0", "a chunked body is refused 411 before a byte is read")
    f.reset()
    a = ab_call(f, "album-create", raw=b"", clen=0)
    check(pd(a.get("status", "")) == b"411 Length Required", "no Content-Length is 411 too")
    f.reset()
    a = ab_call(f, "album-delete", raw=b" " * 513 + b'{"name":"T"}')
    check(pd(a.get("status", "")) == b"413 Payload Too Large" and a.get("nrecv") == "1"
          and pd(a.get("body", "")) == b'{"error":"too large","max":512}',
          "a body past 512 bytes is 413 with the cap, and is drained, not parsed: %s"
          % pd(a.get("body", ""))[:60])
    f.reset()
    a = ab_call(f, "album-create", raw=b'{"name":"T"}', clen=12 + 40)
    ab_no(a, "400", "bad request", "a body that stops short of its length (the client went)")

    # ---- the names: ruling 20's rule, the root, before the gate.
    names_bad = [("..", "a dot-dot"), ("a/b", "a slash"), (".hidden", "a hidden name"),
                 ("a" * 56, "56 bytes"), ("a ", "a trailing space"), ("a.", "a trailing dot"),
                 ("a:b", "a colon"), ("a\\b", "a backslash"), ("café", "a high byte")]
    for route, mk in (("album-create", lambda n: {"name": n}), ("album-delete", lambda n: {"name": n}),
                      ("album-rename", lambda n: {"from": n, "to": "B"}),
                      ("album-rename", lambda n: {"from": "B", "to": n}),
                      ("photo-move", lambda n: {"name": n, "from": "", "to": "B"}),
                      ("photo-copy", lambda n: {"name": "p.jpg", "from": n, "to": "B"}),
                      ("photo-move", lambda n: {"name": "p.jpg", "from": "B", "to": n})):
        for n, why in names_bad:
            f.reset()
            f.knob("mounted=0")                      # the name answers first, the gate never runs
            a = ab_call(f, route, mk(n))
            ab_no(a, "400", "bad name", "%s %s refuses %s" % (route, list(mk(n).keys()), why))
    for route, obj in (("album-create", {"name": ""}), ("album-delete", {"name": ""}),
                       ("album-rename", {"from": "", "to": "B"}),
                       ("album-rename", {"from": "B", "to": ""})):
        f.reset()
        a = ab_call(f, route, obj)
        ab_no(a, "400", "root album", "%s %r: the root album is never created, renamed or deleted"
              % (route, obj))
    f.reset()
    a = ab_call(f, "photo-move", {"name": "", "from": "", "to": "B"})
    ab_no(a, "400", "bad name", "photo-move of an empty photo name")
    for route in ("photo-move", "photo-copy"):
        f.reset()
        a = ab_call(f, route, {"name": "p.jpg", "from": "trips", "to": "Trips"})
        ab_no(a, "409", "same album", "%s between one folder's two spellings is the same album" % route)
        check(a.get("holds") == "0", "…decided before the card is touched")
        f.reset()
        a = ab_call(f, route, {"name": "p.jpg", "from": "", "to": ""})
        ab_no(a, "409", "same album", "%s from the root to the root" % route)

    # ---- the gates: the card gate's own answers, the USB lock-out, a worker that will not let go.
    for route, obj in (("album-create", {"name": "T"}), ("album-rename", {"from": "T", "to": "U"}),
                       ("album-delete", {"name": "T"}),
                       ("photo-move", {"name": "p.jpg", "from": "", "to": "T"}),
                       ("photo-copy", {"name": "p.jpg", "from": "", "to": "T"})):
        f.reset()
        f.mkd(PH + "T")
        f.file(PH + "p.jpg", 100)
        f.knob("wrefuse=1")                          # the card is copying, or handed to a computer
        a = ab_call(f, route, obj)
        check(pd(a.get("status", "")) == b"503 Service Unavailable"
              and pd(a.get("body", "")) == b'{"error":"the card is busy","retry":"later"}'
              and a.get("holds") == "0" and a.get("ncard") == "0" and a.get("wopen") == "0"
              and a.get("wbad") == "0" and a.get("ie") == "0",
              "%s under the USB lock-out: 503 busy, not one card call, no write declared" % route)
        f.reset()
        f.knob("mounted=0")
        a = ab_call(f, route, obj)
        check(pd(a.get("status", "")) == b"503 Service Unavailable"
              and pd(a.get("body", "")) == b'{"error":"no card","card":"none"}'
              and a.get("holds") == "0" and a.get("wopen") == "0" and a.get("wpeak") == "1",
              "%s with no card: the gate's 503, inside the declared write, which closes" % route)
        f.reset()
        f.mkd(PH + "T")
        f.file(PH + "p.jpg", 100)
        f.knob("qrc=%d" % 0x107)                     # ESP_ERR_TIMEOUT: a pass would not stop
        a = ab_call(f, route, obj)
        check(pd(a.get("status", "")) == b"503 Service Unavailable" and a.get("resume") == "1"
              and a.get("holds") == "0" and a.get("ie") == "0" and f.exists(PH + "p.jpg"),
              "%s when the worker will not let go: 503, the hush lifted, nothing touched" % route)

    # ---- album-create.
    f.reset()
    a = ab_call(f, "album-create", {"name": "Trips"})
    ab_ok(a, b'{"state":"created","album":"Trips"}', "album-create")
    check(os.path.isdir(os.path.join(f.root(), PH + "Trips")) and a.get("nmkdir") == "2"
          and pd(a.get("ielast", "")) == b"1|Trips|-" and a.get("ie") == "1"
          and a.get("inval") == "1" and a.get("quies") == "1" and a.get("resume") == "1",
          "the folder stands, the index gains the album (one edit), the walk is queued")
    for clash, why in (("trips", "a folder in another case"), ("TRIPS", "and in capitals")):
        f.reset()
        f.mkd(PH + clash)
        a = ab_call(f, "album-create", {"name": "Trips"})
        ab_no(a, "409", "album exists", "album-create over %s (FAT is case-blind)" % why)
    f.reset()
    f.file(PH + "trips", 10)
    a = ab_call(f, "album-create", {"name": "Trips"})
    ab_no(a, "409", "album exists", "album-create over a FILE of that name")
    f.reset()
    a = ab_call(f, "album-create", {"name": "gallery"})
    ab_no(a, "409", "album exists", "album-create of Gallery: the root already has that name")
    f.reset()
    f.alb("", 0)
    for i in range(15):
        f.alb("A%02d" % i, 0)
    a = ab_call(f, "album-create", {"name": "Trips"})
    ab_no(a, "507", "album table full", "album-create with sixteen albums standing")
    check(not f.exists(PH + "Trips"), "…and no folder is made for it")
    f.reset()
    f.alb("", 0)
    for i in range(14):
        f.alb("A%02d" % i, 0)
    a = ab_call(f, "album-create", {"name": "Trips"})
    ab_ok(a, b'{"state":"created","album":"Trips"}', "album-create into the sixteenth slot")
    f.reset()
    f.knob("ierc=%d" % 0x101)                       # the index edit says no memory
    a = ab_call(f, "album-create", {"name": "Trips"})
    ab_ok(a, b'{"state":"created","album":"Trips"}', "album-create whose index edit failed")
    check(a.get("inval") == "1", "…still queues the walk that will find the folder")

    # ---- album-delete.
    f.reset()
    a = ab_call(f, "album-delete", {"name": "Trips"})
    ab_no(a, "404", "no such album", "album-delete of a folder that is not there")
    f.reset()
    f.file(PH + "Trips", 10)
    a = ab_call(f, "album-delete", {"name": "Trips"})
    ab_no(a, "404", "no such album", "album-delete of a file wearing the name")
    for inner in ("p.jpg", "._p.jpg"):
        f.reset()
        f.file(PH + "Trips/" + inner, 10)
        a = ab_call(f, "album-delete", {"name": "Trips"})
        ab_no(a, "409", "album not empty", "album-delete of a folder holding %s" % inner)
        check(f.exists(PH + "Trips/" + inner), "…and nothing in it is touched")
    f.reset()
    f.mkd(PH + "Trips")
    a = ab_call(f, "album-delete", {"name": "trips"})
    ab_ok(a, b'{"state":"deleted","album":"Trips"}', "album-delete, named in another case")
    check(not f.exists(PH + "Trips") and a.get("nrmdir") == "1"
          and pd(a.get("ielast", "")) == b"3|Trips|-" and a.get("inval") == "1",
          "the folder goes, by the card's spelling, and the index drops it")
    f.reset()
    f.mkd(PH + "Trips")
    f.knob("rmrc=%d" % 39)                          # ENOTEMPTY: filed between the look and now
    a = ab_call(f, "album-delete", {"name": "Trips"})
    ab_no(a, "409", "album not empty", "album-delete whose rmdir finds it filled", untouched=False)
    check(a.get("ie") == "0", "…and the index keeps the album")

    # ---- album-rename: the happy path, every cache moved byte for byte.
    def rename_world():
        f.reset()
        f.file(PH + "Trips/a.jpg", 100)
        f.file(PH + "Trips/b.jpg", 200)
        f.file(PH + "c.jpg", 300)
        ka, kb, kc = f.row("Trips/a.jpg", 100), f.row("Trips/b.jpg", 200), f.row("c.jpg", 300)
        caches5(f, ka, 40)
        caches5(f, kb, 50)
        caches5(f, kc, 60, (".disc", ".th"))
        return ka, kb, kc
    ka, kb, kc = rename_world()
    na, nb = f.key("Holidays/a.jpg", 100), f.key("Holidays/b.jpg", 200)
    a = ab_call(f, "album-rename", {"from": "trips", "to": "Holidays"})
    ab_ok(a, b'{"state":"renamed","from":"Trips","to":"Holidays","photos":2}', "album-rename")
    check(f.exists(PH + "Holidays/a.jpg") and f.exists(PH + "Holidays/b.jpg")
          and not f.exists(PH + "Trips") and f.read(PH + "Holidays/b.jpg") == pat(200),
          "the folder is renamed with its photos in it")
    check(all(f.read(CA + na + e) == pat(40 + i) for i, e in enumerate(EXTS5))
          and all(f.read(CA + nb + e) == pat(50 + i) for i, e in enumerate(EXTS5))
          and cache_at(f, ka) == [] and cache_at(f, kb) == [],
          "every photo's five cache files stand under its new key, byte for byte, none under the old")
    check(cache_at(f, kc, (".disc", ".th")) == [".disc", ".th"],
          "a photo outside the album keeps its cache where it was")
    check(pd(a.get("cclast", "")) == b"2|Trips|Holidays" and a.get("ncarry") == "1"
          and pd(a.get("ielast", "")) == b"2|Trips|Holidays" and a.get("ie") == "1"
          and a.get("inval") == "1",
          "the crops rows go with the album and the index renames it: one carry, one edit")
    check(a.get("pagecards") == "11" and a.get("quies") == "3",
          "each cache rename and the folder's own is a page card piece (11), and the hold is "
          "renewed per photo")
    # refusals
    f.reset()
    a = ab_call(f, "album-rename", {"from": "Trips", "to": "Holidays"})
    ab_no(a, "404", "no such album", "album-rename of a folder that is not there")
    for clash in ("holidays", "HOLIDAYS"):
        rename_world()
        f.mkd(PH + clash)
        a = ab_call(f, "album-rename", {"from": "Trips", "to": "Holidays"})
        ab_no(a, "409", "album exists", "album-rename onto %s (case-folded)" % clash)
    rename_world()
    a = ab_call(f, "album-rename", {"from": "Trips", "to": "TRIPS"})
    ab_no(a, "409", "album exists", "album-rename to its own name in another case")
    rename_world()
    a = ab_call(f, "album-rename", {"from": "Trips", "to": "Gallery"})
    ab_no(a, "409", "album exists", "album-rename to Gallery, the root's name")
    ka, kb, kc = rename_world()
    a = ab_call(f, "album-rename", {"from": "Trips", "to": "L" * 50})
    ab_no(a, "400", "bad name", "album-rename to a name its photos' paths would not fit")
    check(cache_at(f, ka) == list(EXTS5) and f.exists(PH + "Trips/a.jpg") and a.get("nrename") == "0",
          "…refused before one file moves")
    # the mid-failure rule: undo
    ka, kb, kc = rename_world()
    f.knob("rnat=7")                                 # b's .peek: a's five went, b's .disc went
    a = ab_call(f, "album-rename", {"from": "Trips", "to": "Holidays"})
    ab_no(a, "500", "the card refused the write", "album-rename whose 7th cache rename fails",
          untouched=False)
    check(all(f.read(CA + ka + e) == pat(40 + i) for i, e in enumerate(EXTS5))
          and all(f.read(CA + kb + e) == pat(50 + i) for i, e in enumerate(EXTS5))
          and cache_at(f, na) == [] and cache_at(f, nb) == [],
          "UNDO: every cache file is back under its old key, byte for byte, none under the new")
    check(f.exists(PH + "Trips/a.jpg") and not f.exists(PH + "Holidays")
          and a.get("ncarry") == "0" and a.get("ie") == "0",
          "…the folder never moved, no crops row was carried, the index was not edited")
    # the mid-failure rule: an undo the card refuses un-caches
    ka, kb, kc = rename_world()
    f.knob("rnfrom=7")                               # the 7th and every rename after it fail
    a = ab_call(f, "album-rename", {"from": "Trips", "to": "Holidays"})
    ab_no(a, "500", "the card refused the write", "album-rename whose undo is refused too",
          untouched=False)
    check(cache_at(f, na) == [] and cache_at(f, nb) == [],
          "UN-CACHE: nothing is left under a new key, whatever the undo could not rename")
    check(cache_at(f, ka) == [] and cache_at(f, kb) == [".peek", ".th", ".jpg", ".crop.jpg"],
          "…the files that could not go home are gone (the pass re-converts), the rest stand")
    check(f.exists(PH + "Trips/a.jpg") and a.get("ie") == "0", "…and the folder never moved")
    # the folder itself refuses: every cache comes home and the crops rows are carried back
    ka, kb, kc = rename_world()
    f.knob("rnat=11")                                # after the ten cache renames
    a = ab_call(f, "album-rename", {"from": "Trips", "to": "Holidays"})
    ab_no(a, "500", "the card refused the write", "album-rename whose folder rename fails",
          untouched=False)
    check(all(f.read(CA + ka + e) == pat(40 + i) for i, e in enumerate(EXTS5))
          and cache_at(f, na) == [] and cache_at(f, nb) == []
          and a.get("ncarry") == "2" and pd(a.get("cclast", "")) == b"2|Holidays|Trips"
          and a.get("ie") == "0",
          "…every cache back, the crops rows carried back, the index untouched")
    for rc, status, words in ((-1, "500", "the card refused the write"),
                              (0x107, "503", "the card is busy")):
        ka, kb, kc = rename_world()
        f.knob("ccrc=%d" % rc)
        a = ab_call(f, "album-rename", {"from": "Trips", "to": "Holidays"})
        check(pd(a.get("status", "")).startswith(status.encode()) and words.encode() in pd(a.get("body", ""))
              and all(f.read(CA + ka + e) == pat(40 + i) for i, e in enumerate(EXTS5))
              and cache_at(f, na) == [] and f.exists(PH + "Trips/a.jpg") and a.get("ie") == "0",
              "album-rename whose crops carry answers %d: %s, every cache back, nothing moved"
              % (rc, status))

    # ---- photo-move.
    def move_world(src_album="", name="p1.jpg", size=1000):
        f.reset()
        f.mkd(PH + "Trips")
        sp = (src_album + "/" if src_album else "") + name
        f.file(PH + sp, size)
        k = f.row(sp, size)
        caches5(f, k, 30)
        return k
    k = move_world()
    nk = f.key("Trips/p1.jpg", 1000)
    a = ab_call(f, "photo-move", {"name": "P1.JPG", "from": "", "to": "trips"})
    ab_ok(a, b'{"state":"moved","name":"p1.jpg","from":"","to":"Trips"}', "photo-move root -> Trips")
    check(f.read(PH + "Trips/p1.jpg") == pat(1000) and not f.exists(PH + "p1.jpg"),
          "the photo moves, in the card's own spelling")
    check(all(f.read(CA + nk + e) == pat(30 + i) for i, e in enumerate(EXTS5)) and cache_at(f, k) == [],
          "its five cache files stand under the new path's key, byte for byte")
    check(pd(a.get("cclast", "")) == b"4|p1.jpg|Trips/p1.jpg"
          and pd(a.get("ielast", "")) == b"4|p1.jpg|Trips/p1.jpg" and a.get("inval") == "1",
          "its crops row and its index row go with it, by display path")
    # gal8 (owner, 2026-11-20): a 53-byte name fits the root but not `Trips/` — it goes in cut
    # to fit, the extension kept, and the answer says what it is called there
    LONG = "5ef3af51-f88c-4b16-b188-b4a7e644c42b-1_all_226354.jpg"
    FIT = LONG[:55 - len("Trips/") - 4] + ".jpg"
    k = move_world(name=LONG)
    nk = f.key("Trips/" + FIT, 1000)
    a = ab_call(f, "photo-move", {"name": LONG, "from": "", "to": "Trips"})
    ab_ok(a, ('{"state":"moved","name":"%s","from":"","to":"Trips","as":"%s"}' % (LONG, FIT)).encode(),
          "photo-move of a name too long for the album: moved, cut to fit")
    check(len("Trips/" + FIT) == 55 and f.read(PH + "Trips/" + FIT) == pat(1000)
          and not f.exists(PH + LONG) and cache_at(f, nk) == list(EXTS5),
          "it stands in Trips as a 55-byte path, its cache under that path's key")
    check(pd(a.get("ielast", "")) == ("4|%s|Trips/%s" % (LONG, FIT)).encode(),
          "and its index row goes to the fitted path")
    k = move_world(name=LONG)
    f.file(PH + "Trips/" + FIT, 7)                       # the cut name is taken already
    FIT2 = LONG[:55 - len("Trips/") - 4 - 4] + " (2).jpg"
    a = ab_call(f, "photo-move", {"name": LONG, "from": "", "to": "Trips"})
    check(pd(a.get("status", "")) == b"200 OK" and ('"as":"%s"' % FIT2).encode() in pd(a.get("body", ""))
          and f.read(PH + "Trips/" + FIT2) == pat(1000) and f.read(PH + "Trips/" + FIT) == pat(7),
          "a cut name that meets another takes (2), the other untouched")
    f.reset()
    f.mkd(PH + "A" * 51)
    f.file(PH + "abc.jpg", 1000)
    f.row("abc.jpg", 1000)
    a = ab_call(f, "photo-move", {"name": "abc.jpg", "from": "", "to": "A" * 51})
    ab_no(a, "400", "bad name", "photo-move into an album with no room for one byte of name")
    check(f.exists(PH + "abc.jpg") and a.get("nrename") == "0", "and nothing moves")
    k = move_world(name=LONG)
    a = ab_call(f, "photo-copy", {"name": LONG, "from": "", "to": "Trips"})
    check(pd(a.get("status", "")) == b"200 OK" and ('"as":"%s"' % FIT).encode() in pd(a.get("body", ""))
          and f.read(PH + "Trips/" + FIT) == pat(1000) and f.read(PH + LONG) == pat(1000),
          "photo-copy fits the name the same way, the original kept")

    k = move_world("Trips")
    nk = f.key("p1.jpg", 1000)
    a = ab_call(f, "photo-move", {"name": "p1.jpg", "from": "Trips", "to": ""})
    ab_ok(a, b'{"state":"moved","name":"p1.jpg","from":"Trips","to":""}', "photo-move Trips -> root")
    check(f.exists(PH + "p1.jpg") and cache_at(f, nk) == list(EXTS5) and cache_at(f, k) == [],
          "…and back to the root, its cache keyed by the bare name again")
    k = move_world()
    nk = f.key("Trips/p1.jpg", 1000)
    f.file(CA + nk + ".disc", 9)                     # a stale file under the new key, owner gone
    a = ab_call(f, "photo-move", {"name": "p1.jpg", "from": "", "to": "Trips"})
    ab_ok(a, b'{"state":"moved","name":"p1.jpg","from":"","to":"Trips"}',
          "photo-move over a stale cache file nobody owns")
    check(f.read(CA + nk + ".disc") == pat(30), "…the photo's own .disc replaces it (FAT renames never do)")
    k = move_world()
    f.file(PH + "p1.jpg", 1001)                     # the row is stale: the card's bytes moved
    stale = f.key("p1.jpg", 1001)
    caches5(f, stale, 70)
    a = ab_call(f, "photo-move", {"name": "p1.jpg", "from": "", "to": "Trips"})
    ab_ok(a, b'{"state":"moved","name":"p1.jpg","from":"","to":"Trips"}', "photo-move of a stale row")
    check(cache_at(f, f.key("Trips/p1.jpg", 1001)) == list(EXTS5) and cache_at(f, k) == list(EXTS5),
          "a row whose size is not the card's: the key comes from the file, the row's stays")
    for obj, status, words, why in (
            ({"name": "p1.jpg", "from": "Nope", "to": "Trips"}, "404", "no such album", "a source album that is not there"),
            ({"name": "p1.jpg", "from": "", "to": "Nope"}, "404", "no such album", "a target album that is not there"),
            ({"name": "p2.jpg", "from": "", "to": "Trips"}, "404", "no such photo", "a photo that is not there")):
        move_world()
        a = ab_call(f, "photo-move", obj)
        ab_no(a, status, words, "photo-move: %s" % why)
    k = move_world()
    f.file(PH + "Trips/P1.jpg", 5)
    a = ab_call(f, "photo-move", {"name": "p1.jpg", "from": "", "to": "Trips"})
    ab_no(a, "409", "photo exists", "photo-move onto the same name in another case")
    check(f.exists(PH + "p1.jpg") and cache_at(f, k) == list(EXTS5), "…and nothing moved")
    f.reset()
    f.mkd(PH + "T" * 50)
    f.file(PH + "abcdef.jpg", 10)
    a = ab_call(f, "photo-move", {"name": "abcdef.jpg", "from": "", "to": "T" * 50})
    ab_no(a, "400", "bad name", "photo-move to a path past 55 bytes")
    f.reset()
    f.mkd(PH + "Trips")
    f.mkd(PH + "p1.jpg")
    a = ab_call(f, "photo-move", {"name": "p1.jpg", "from": "", "to": "Trips"})
    ab_no(a, "404", "no such photo", "photo-move of a folder wearing a photo's name")
    # mid-failure: undo
    k = move_world()
    f.knob("rnat=3")
    a = ab_call(f, "photo-move", {"name": "p1.jpg", "from": "", "to": "Trips"})
    ab_no(a, "500", "the card refused the write", "photo-move whose 3rd cache rename fails")
    check(all(f.read(CA + k + e) == pat(30 + i) for i, e in enumerate(EXTS5))
          and cache_at(f, f.key("Trips/p1.jpg", 1000)) == [] and f.exists(PH + "p1.jpg"),
          "UNDO: the photo's cache is home byte for byte and the photo never moved")
    k = move_world()
    f.knob("rnfrom=3")
    a = ab_call(f, "photo-move", {"name": "p1.jpg", "from": "", "to": "Trips"})
    check(cache_at(f, f.key("Trips/p1.jpg", 1000)) == []
          and cache_at(f, k) == [".th", ".jpg", ".crop.jpg"]
          and f.exists(PH + "p1.jpg") and a.get("ie") == "0",
          "UN-CACHE: an undo the card refuses leaves nothing under the new key")
    k = move_world()
    f.knob("rnat=6")                                 # the photo's own rename, after its five
    a = ab_call(f, "photo-move", {"name": "p1.jpg", "from": "", "to": "Trips"})
    ab_no(a, "500", "the card refused the write", "photo-move whose file rename fails",
          untouched=False)
    check(cache_at(f, k) == list(EXTS5) and f.exists(PH + "p1.jpg") and a.get("ncarry") == "2"
          and pd(a.get("cclast", "")) == b"4|Trips/p1.jpg|p1.jpg" and a.get("ie") == "0",
          "…its cache home, its crops row carried back, the index untouched")
    k = move_world()
    f.knob("ccrc=-1")
    a = ab_call(f, "photo-move", {"name": "p1.jpg", "from": "", "to": "Trips"})
    check(pd(a.get("status", "")).startswith(b"500") and cache_at(f, k) == list(EXTS5)
          and f.exists(PH + "p1.jpg") and a.get("ie") == "0",
          "photo-move whose crops carry fails: the cache comes home and the photo stays")

    # ---- photo-copy.
    def copy_world(size=70000, exts=EXTS5):
        f.reset()
        f.mkd(PH + "Trips")
        f.file(PH + "p1.jpg", size)
        k = f.row("p1.jpg", size)
        caches5(f, k, 40000, exts)
        return k
    k = copy_world()
    nk = f.key("Trips/p1.jpg", 70000)
    a = ab_call(f, "photo-copy", {"name": "p1.jpg", "from": "", "to": "Trips"})
    ab_ok(a, b'{"state":"copied","name":"p1.jpg","from":"","to":"Trips"}', "photo-copy")
    check(f.read(PH + "Trips/p1.jpg") == pat(70000) and f.read(PH + "p1.jpg") == pat(70000),
          "the copy is the original's bytes, and the original stands")
    check(all(f.read(CA + nk + e) == pat(40000 + i) for i, e in enumerate(EXTS5))
          and all(f.read(CA + k + e) == pat(40000 + i) for i, e in enumerate(EXTS5)),
          "its cache files are copied under the copy's key, byte for byte; the original keeps its own")
    check(pd(a.get("cclast", "")) == b"5|p1.jpg|Trips/p1.jpg"
          and pd(a.get("ielast", "")) == b"5|p1.jpg|Trips/p1.jpg" and a.get("inval") == "1",
          "the crops row is cloned and the index gains the copy READY (COPY, not COPY_BARE)")
    want_pieces = sum((n + 32767) // 32768 + 1 for n in [70000] + [40000 + i for i in range(5)])
    check(a.get("pagecards") == str(want_pieces),
          "every piece of the copy renews the page's lease: %s of %d" % (a.get("pagecards"), want_pieces))
    check(int(a.get("wmax", "0")) <= 32768 and not f.exists("images/album_app/.up/copy.tmp"),
          "one 32 KB piece per hold, and the temp never outlives the call")
    copy_world()
    f.knob("free=%d" % (70000 + 5 * 40000 + 8 * 1024 * 1024 - 1))
    a = ab_call(f, "photo-copy", {"name": "p1.jpg", "from": "", "to": "Trips"})
    ab_no(a, "507", "card full", "photo-copy one byte short of the gallery's floor")
    check(not f.exists(PH + "Trips/p1.jpg") and a.get("nwrite") == "0", "…and nothing is written")
    copy_world()
    f.knob("free=%d" % (70000 + 10 + 40000 * 5 + 8 * 1024 * 1024))
    a = ab_call(f, "photo-copy", {"name": "p1.jpg", "from": "", "to": "Trips"})
    ab_ok(a, b'{"state":"copied","name":"p1.jpg","from":"","to":"Trips"}', "photo-copy with exactly room")
    copy_world()
    f.file(PH + "Trips/P1.JPG", 5)
    a = ab_call(f, "photo-copy", {"name": "p1.jpg", "from": "", "to": "Trips"})
    ab_no(a, "409", "photo exists", "photo-copy onto the name in another case")
    copy_world()
    a = ab_call(f, "photo-copy", {"name": "p9.jpg", "from": "", "to": "Trips"})
    ab_no(a, "404", "no such photo", "photo-copy of a photo that is not there")
    # mid-failure: the original copy lands, a cache file does not — un-cached
    k = copy_world()
    f.knob("wat=5 werr=5")                           # the 5th write: the .disc's second piece
    a = ab_call(f, "photo-copy", {"name": "p1.jpg", "from": "", "to": "Trips"})
    ab_ok(a, b'{"state":"copied","name":"p1.jpg","from":"","to":"Trips"}',
          "photo-copy whose cache copy fails")
    check(f.read(PH + "Trips/p1.jpg") == pat(70000) and cache_at(f, nk) == []
          and cache_at(f, k) == list(EXTS5) and pd(a.get("ielast", "")) == b"6|p1.jpg|Trips/p1.jpg"
          and not f.exists("images/album_app/.up/copy.tmp"),
          "UN-CACHE: the copy stands with no cache file at all and goes in PENDING (COPY_BARE)")
    k = copy_world()
    f.knob("wat=2 werr=5")                           # the original's second piece
    a = ab_call(f, "photo-copy", {"name": "p1.jpg", "from": "", "to": "Trips"})
    ab_no(a, "500", "the card refused the write", "photo-copy whose original's copy fails",
          untouched=False)
    check(not f.exists(PH + "Trips/p1.jpg") and not f.exists("images/album_app/.up/copy.tmp")
          and a.get("ie") == "0" and a.get("ncarry") == "0"
          and cache_at(f, nk) == [], "…no copy, no temp, no cache under the copy's key")
    copy_world()
    f.knob("wshort=100")                             # FAT's answer to a full card
    a = ab_call(f, "photo-copy", {"name": "p1.jpg", "from": "", "to": "Trips"})
    ab_no(a, "507", "card full", "photo-copy that the card fills under", untouched=False)
    check(not f.exists(PH + "Trips/p1.jpg") and not f.exists("images/album_app/.up/copy.tmp")
          and a.get("ie") == "0", "…and leaves no half copy, no temp, no index edit")
    copy_world()
    f.knob("ccrc=-1")
    a = ab_call(f, "photo-copy", {"name": "p1.jpg", "from": "", "to": "Trips"})
    check(pd(a.get("status", "")).startswith(b"500") and not f.exists(PH + "Trips/p1.jpg")
          and a.get("ie") == "0" and a.get("viol") == "0",
          "photo-copy whose crops carry fails: the copy goes again and the index is untouched")
    f.reset()
    f.file(PH + "Trips/p1.jpg", 70000)
    f.row("Trips/p1.jpg", 70000)
    f.race("p1.jpg", 3)                              # a USB host files the root's p1.jpg mid-copy
    a = ab_call(f, "photo-copy", {"name": "p1.jpg", "from": "Trips", "to": ""})
    ab_no(a, "409", "photo exists", "photo-copy whose target is filed while it streams",
          untouched=False)
    check(f.read(PH + "p1.jpg") == b"0123456789" and not f.exists("images/album_app/.up/copy.tmp")
          and a.get("ie") == "0", "…the host's file stands, the temp is gone, nothing is indexed")
    k = copy_world(500, (".disc",))
    a = ab_call(f, "photo-copy", {"name": "p1.jpg", "from": "", "to": "Trips"})
    ab_ok(a, b'{"state":"copied","name":"p1.jpg","from":"","to":"Trips"}', "photo-copy of a half-cached photo")
    check(cache_at(f, f.key("Trips/p1.jpg", 500)) == [".disc"],
          "…copies the cache files it has and invents none")


def strip_c(text):
    """comments and string literals out: the lints read code, not prose."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            j = text.find("*/", i + 2)
            # the comment's own line breaks stay, so every line number below is the file's
            out.append("\n" * text.count("\n", i, n if j < 0 else j))
            i = n if j < 0 else j + 2
        elif c == "/" and i + 1 < n and text[i + 1] == "/":
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif c == '"':
            i += 1
            while i < n and text[i] != '"':
                i += 2 if text[i] == "\\" else 1
            i += 1
            out.append('""')
        else:
            out.append(c)
            i += 1
    return "".join(out)


def ck_httpx11(f):
    """gal7-4 §4: the two new routes through the fixture. The state's exact shape; the
    settings refusals writing nothing (ncfg=0 is the witness); the answer being the
    re-read and never an echo; the member order of a partial failure kept. Row 10 is
    the gate's OWN family — this fixture compiles no gate (orb_page.c's suites own the
    token and the Origin rows, and §5's git diff proves this step did not touch them),
    so the row proves the registry shape here: the two new paths dispatch through the
    table and its method rule, and through nothing else."""
    def post(body):
        f.body(body)
        f.knob("clen=%d" % len(body))
        return f.call(URIS["settings"], method="POST")

    # ---- row 1: two albums, slideshow armed: the exact JSON, keys in §2's order.
    f.reset()
    f.alb("", 12)                                       # the root: the engine's empty name
    f.alb("2019 Road Trip", 8)
    f.knob("unnamed=2 tbad=1 tmore=0 nextms=41234 ready=-6")
    a = f.call(URIS["state"])
    want = (b'{"albums":[{"name":"Gallery","count":12,"cur":true},'
            b'{"name":"2019 Road Trip","count":8,"cur":false}],'
            b'"bad_folders":1,"folders_more":0,"unnamed":2,'
            b'"paused":false,"album":0,"trans":"cross-fade","trans_ms":400,'
            b'"interval_ms":60000,"order":"in turn","ready":"loading","next_in_ms":41234}')
    check(pd(a.get("body", "")) == want and pd(a.get("status", "")) == b"200 OK"
          and a.get("ncfg") == "0",
          "GET state answers the one object, root spelled Gallery, rung answered as ms")

    # gal8 (Gold, 2026-11-20): a card up answers its index, and the viewer is asked by the app's
    # flash slot — the registry index answered DENIED for every card app
    f.reset()
    f.alb("", 12)
    f.knob("ready=3")
    a = f.call(URIS["state"])
    check(b'"ready":"shown"' in pd(a.get("body", "")) and a.get("rslot") == "5",
          "a photo up (ready() answers its index 3) is \"shown\", asked of the app's flash slot (%s)"
          % a.get("rslot"))

    # ---- row 2: no card. The settings still answer; albums is empty and ready says so.
    f.reset()
    f.knob("mounted=0 ready=-2")
    a = f.call(URIS["state"])
    want = (b'{"albums":[],"bad_folders":0,"folders_more":0,"unnamed":0,'
            b'"paused":false,"album":0,"trans":"cross-fade","trans_ms":400,'
            b'"interval_ms":60000,"order":"in turn","ready":"nocard","next_in_ms":-1}')
    check(pd(a.get("body", "")) == want and pd(a.get("status", "")) == b"200 OK",
          "GET state with no card: the NVS truth stands, the card's halves empty")
    f.reset()
    f.alb("", 3)
    f.knob("albrc=-1000")                               # NO_ENGINE: no table to answer
    a = f.call(URIS["state"])
    check(pd(a.get("body", "")).startswith(b'{"albums":[],"bad_folders":0'),
          "…and a worker that never stood up answers the same empty table, not an error")

    # ---- row 3: POST paused — one cfg_set in the dump, and the answer is the store's.
    f.reset()
    f.alb("", 12)
    f.knob("nextms=41234")
    a = post('{"paused":true}')
    body = pd(a.get("body", ""))
    check(a.get("ncfg") == "1" and pd(a.get("cfgw", "")) == b"paused=1"
          and pd(a.get("status", "")) == b"200 OK"
          and b'"paused":true' in body and body.startswith(b'{"albums":[')
          and b'"next_in_ms":-1' in body,
          "POST settings: one write, the answer is the re-read, and a pause ends the promise")

    # ---- row 4: a name lands on its index; the re-read says so in numbers.
    f.reset()
    f.alb("", 12)
    f.alb("2019 Road Trip", 8)
    a = post('{"album":"2019 Road Trip"}')
    body = pd(a.get("body", ""))
    check(a.get("ncfg") == "1" and pd(a.get("cfgw", "")) == b"album=1"
          and b'"album":1,' in body
          and b'"name":"Gallery","count":12,"cur":false}' in body
          and b'"name":"2019 Road Trip","count":8,"cur":true}' in body,
          "POST settings: the page's name becomes the store's index, cur and all")

    # ---- row 5: the refusals of §2's table, each writing NOTHING (ncfg=0 is the row).
    f.reset()
    f.alb("", 3)
    f.alb("Birthday", 0)
    f.alb("Road trip", 7)
    for body, status, why in (
            ('{"trans":"fade"}', 400, b'"error":"bad_trans"'),
            ('{"trans_ms":300}', 400, b'"error":"bad_trans_ms"'),
            ('{"album":"No Such Folder"}', 404, b'"error":"no_such_album"'),
            ('{"album":17}', 400, b'"error":"album refused:'),
            ('{"album":-1}', 400, b'"error":"album refused:'),
            ('{"paused":"yes"}', 400, b'"error":"paused refused:'),
            ('{"interval":9}', 400, b'"error":"interval refused:'),
            ('{"interval":"30 s"}', 400, b'"error":"interval refused:'),
            ('{"album":true}', 400, b'"error":"album refused:'),
            ('{"album":9}', 400, b'"error":"no_such_album"')):
        a = post(body)
        check(a.get("ncfg") == "0" and pd(a.get("body", "")).find(why) >= 0
              and pd(a.get("status", "")).startswith(("%d" % status).encode()),
              "refusal %s: %d, %s, and zero writes (row 5)"
              % (body, status, why.decode(errors="replace")))

    # ---- row 6: a name the photo rule refuses is no_such_album too, in 400's coat —
    # one word for both absences, and the tally beside it is where the split is told.
    f.reset()
    f.alb("", 3)
    f.knob("tbad=1")
    a = post('{"album":"Photos/Bad*Name"}')
    check(pd(a.get("status", "")) == b"400 Bad Request"
          and pd(a.get("body", "")) == b'{"error":"no_such_album"}' and a.get("ncfg") == "0",
          "row 6: the walk-refused name answers the same word as the absent one, in 400's")

    # ---- row 7: three keys in one body, one answer; and a partial failure keeps the first.
    f.reset()
    f.alb("", 12)
    f.alb("2019 Road Trip", 8)
    a = post('{"trans":"slide left","album":1,"paused":true}')
    check(a.get("ncfg") == "3" and pd(a.get("cfgw", "")) == b"trans=2,album=1,paused=1"
          and pd(a.get("status", "")) == b"200 OK"
          and b'"trans":"slide left"' in pd(a.get("body", "")),
          "three writes in the order the body named them, one re-read, one answer")
    f.reset()
    f.alb("", 12)
    f.alb("2019 Road Trip", 8)
    a = post('{"paused":true,"trans":"blend"}')
    check(pd(a.get("status", "")) == b"400 Bad Request"
          and pd(a.get("body", "")) == b'{"error":"bad_trans"}'
          and a.get("ncfg") == "1" and pd(a.get("cfgw", "")) == b"paused=1",
          "a failure mid-object answers for the key that failed and keeps the earlier write")

    # ---- row 8: the cap straddled, the broken bodies, the %-escaped key.
    f.reset()
    pad = '{"paused":true}' + " " * (512 - len('{"paused":true}'))
    a = post(pad)
    check(pd(a.get("status", "")) == b"200 OK" and a.get("ncfg") == "1",
          "exactly 512 bytes of body is read whole (the cap is the cap, not a suggestion)")
    for body, why in ((pad + " ", b'"error":"bad_body"'),          # 513: one byte over
                      ('{"paused":tru', b'"error":"bad_body"'),    # a truncated object
                      ('{"paused":true\x00}', b'"error":"bad_body"'),   # a NUL in the body
                      ('["paused"]', b'"error":"bad_body"'),       # a body with no object
                      ('{"interval%41":1}', b'"error":"unknown field"')):
        f.reset()
        a = post(body)
        check(pd(a.get("status", "")) == b"400 Bad Request"
              and why in pd(a.get("body", "")) and a.get("ncfg") == "0",
              "row 8: %.20r answers 400 %s" % (body, why.decode()))
    f.reset()
    f.knob("te=1")
    f.body('{"paused":true}')
    f.knob("clen=14")
    a = f.call(URIS["settings"], method="POST")
    check(pd(a.get("status", "")) == b"411 Length Required",
          "a chunked body is refused the way crop refuses it")

    # ---- the re-read rule, its own row: an accepted body never answers as itself.
    f.reset()
    f.alb("", 5)
    a = post('{"trans":"zoom"}')
    check(pd(a.get("body", "")).startswith(b'{"albums":[')
          and b'"trans":"zoom"' in pd(a.get("body", "")),
          "the answer is the state object, never the request wearing its clothes")
    a = post('{"trans":"zoom","trans":"hard cut"}')
    check(a.get("ncfg") == "1" and pd(a.get("cfgw", "")) == b"trans=4"
          and b'"trans":"zoom"' in pd(a.get("body", "")),
          "a second key says nothing the first did not: first wins, one write")

    # ---- the store's own refusal, in the door's sentence — and the door's status, which
    # for NO_MEM is the 500 of a server that could not write, not a 400 for the sender.
    f.reset()
    f.knob("cfgfail=1")
    a = post('{"paused":true}')
    check(pd(a.get("status", "")) == b"500 Internal Server Error"
          and b'"error":"paused refused:' in pd(a.get("body", "")) and a.get("ncfg") == "0",
          "a store that says NO_MEM is the door's sentence at the door's status, dump empty")
    f.reset()
    f.knob("appoff=1")
    a = post('{"paused":true}')
    check(pd(a.get("status", "")) == b"404 Not Found",
          "no gallery row in the app table is the door's 404")

    # ---- rows 9 and 10: the registry shape, unchanged by this step (row 9's other half
    # is ck_lints: ten rows, each answered by the handler its path names).
    f.reset()
    a = f.call(URIS["state"], method="POST")
    check(a.get("found") == "0", "a POST to state dispatches to nothing (§6's methods)")
    a = f.call(URIS["settings"])
    check(a.get("found") == "0", "a GET to settings dispatches to nothing too")
    a = f.call("/api/v1/pages/gallery/state")
    check(a.get("found") == "0", "the two new paths ride the same slug prefix: no other answers")
    a = f.call("/photos/album/state")
    check(a.get("found") == "0", "…and a path without the registry's shape reaches no handler")


def ck_lints():
    """design §8's lints over the shipped orb_photo_http.c — gal3-4's rules, gal3-5's table."""
    raw = open(HTTP_C).read()
    code = strip_c(raw)
    lines = code.splitlines()

    # a helper that takes the DIR* is called from inside the caller's hold (§7's batch rule)
    def fn_head(k):
        for i in range(k, -1, -1):
            if i and re.match(r"^\S", lines[i]) and "(" in lines[i]:
                return lines[i]
        return ""

    # every lock/unlock pair, as regions: a handler that never unlocks dies with the card.
    regions, stack = [], []
    for i, l in enumerate(lines):
        if re.search(r"\borb_sd_lock\s*\(", l):
            stack.append(i)
        if re.search(r"\borb_sd_unlock\s*\(", l):
            if not stack:
                check(False, "orb_sd_unlock at line %d with no lock before it" % (i + 1))
            else:
                regions.append((stack.pop(), i))
    check(not stack, "every orb_sd_lock in the file has its unlock (open at %s)" % stack)
    check(len(regions) >= 12, "the file takes the card lock %d times" % len(regions))
    for i, j in regions:
        between = "\n".join(lines[i + 1:j])
        exc = "ORB_GAL_WALK_BATCH" in between                             # §7's readdir batch
        check(not re.search(r"httpd_|vTaskDelay|orb_photo_quiesce|orb_photo_ensure_dirs|"
                            r"\bfor\b|\bwhile\b", between) or exc,
              "nothing between lock and unlock but card work (line %d)" % (i + 1))
    def in_hold(k):
        return any(i <= k <= j for i, j in regions)
    callw = re.compile(r"\b(open|read|write|close|stat|unlink|rename|mkdir|rmdir|opendir|readdir|"
                       r"closedir)\s*\(")
    for k, l in enumerate(lines):
        for m in callw.finditer(l):
            if re.search(r"\bfor\s*\(.*\bunlink\s*\(", l) or "mkdtemp" in l:
                continue                          # a scan that names unlink, and §7's own dirs
            if "DIR *" in fn_head(k):               # a walk helper: its readdir rides the hold
                continue
            check(in_hold(k), "the card call %s( at line %d sits inside a hold" % (m.group(1), k + 1))

    for bad in ("display_tile_lend", "Access-Control", "HTTP_OPTIONS", "Origin", "ORB_SD_BASE",
                "index.bin", "nvs_", "esp_ota_", "esp_partition_", "spi_flash"):
        check(bad not in raw, "the file never names %s (§8)" % bad)
    check("CONFIG_ORB_SD_ENABLE" in raw and "#if CONFIG_ORB_SD_ENABLE" in raw,
          "the handlers are gated on the card being in the build (§6)")

    for k, l in enumerate(lines):
        if re.match(r"static (?!const)[\w ]+[\* ]\w+\[", l):
            check("EXT_RAM_BSS_ATTR" in raw.splitlines()[k] or "EXT_RAM_BSS_ATTR" in l,
                  "the file-scope array at line %d is PSRAM (§8)" % (k + 1))
    hs = [k for k, l in enumerate(lines) if re.match(r"static esp_err_t h_gal_", l)]
    check(len(hs) == 17, "seventeen h_gal_ handlers, as the table has rows (got %d)" % len(hs))
    for k in hs:
        nxt = next(l for l in lines[k + 1:] if l.strip() and l.strip() not in ("{", ")) {"))
        check("gal_http_allowed(req)" in nxt,
              "the handler at line %d calls the seam first (§8)" % (k + 1))
    check(re.search(r"EXT_RAM_BSS_ATTR static char gal_q\[1025\];", raw) is not None,
          "the query buffer is the one 1025-byte PSRAM static, the 414 bound's witness")
    check(re.search(r"EXT_RAM_BSS_ATTR static char gal_batch\[ORB_GAL_WALK_BATCH\]\[", raw)
          is not None,
          "delete-all's readdir batch is the one PSRAM static the §6 row names")

    # §6's table plus ruling 29's thumb and gal7-4's two rows, line by line, in its gal3-6 shape:
    # registry rows under the gallery slug — eleven paths, this order, these methods, these
    # handlers, and nothing httpd-shaped left.
    want = [("list", "HTTP_GET"), ("preview", "HTTP_GET"), ("thumb", "HTTP_GET"), ("thumbs", "HTTP_GET"), ("cropjpg", "HTTP_GET"),
            ("orig", "HTTP_GET"), ("add", "HTTP_POST"), ("crop", "HTTP_POST"),
            ("delete", "HTTP_POST"), ("delete-all", "HTTP_POST"),
            ("state", "HTTP_GET"), ("settings", "HTTP_POST"),
            ("album-create", "HTTP_POST"), ("album-rename", "HTTP_POST"),
            ("album-delete", "HTTP_POST"), ("photo-move", "HTTP_POST"),
            ("photo-copy", "HTTP_POST")]
    ROWS = re.compile(r'^\s*\{ "([\w-]+)",\s+(HTTP_(?:GET|POST)),\s+(h_gal_\w+) \},\s*(?:/\*.*)?$',
                      re.M)
    def rows_of(t):
        return [(m.group(1), m.group(2)) for m in ROWS.finditer(t)]
    got = rows_of(raw)
    check(got == want, "the table is §6's seventeen routes in order and no others (%r)" % (got,))
    check([m.group(3) for m in ROWS.finditer(raw)] ==
          ["h_gal_" + p.replace("-", "_") + "_r" for p, _ in want],
          "every row's handler is the one its path names")
    check("httpd_uri_t" not in raw and "httpd_register_uri_handler" not in raw
          and '{ .uri = "' not in raw,
          "the file never touches httpd's raw table again (gal3-6)")
    check(re.search(r'orb_page_routes_add_cap\(\s*CAP_PHOTOS,\s*s_routes,\s*\n?\s*sizeof s_routes',
                    raw) is not None and re.search(r'orb_page_routes_add\(', raw) is None,
          "§71.4: the table goes up as one, for the photos permission, and never by slug")
    for p, _ in want:
        h = "h_gal_" + p.replace("-", "_")
        check(("GAL_ROUTED(%s)" % h) in raw,
              "§71: %s runs inside the route window (claim, handler, unclaim)" % h)
    check(re.search(r"esp_err_t orb_photo_http_init\(void\)", raw) is not None
          and re.search(r"\(void\)server", raw) is None,
          "the door is orb_photo_http_init(void), server-free")
    # mutants of every pin above, at the string level: a pin nobody can break is no pin.
    check(rows_of(raw.replace('    { "orig",', '    { "origx",', 1)) != want,
          "the rows pin bites: a renamed path leaves the table")
    check(rows_of(raw.replace(' "cropjpg",    HTTP_GET', ' "cropjpg",   HTTP_POST', 1)) != want,
          "the rows pin bites: a flipped method leaves the table")
    check("httpd_uri_t" in raw.replace("orb_page_routes_add", "httpd_uri_t", 1),
          "the httpd ban's needle exists to be seen (the mutant re-plants it)")
    for w in ("411 Length Required", "413 Payload Too Large", "507 Insufficient Storage",
              "415 Unsupported Media Type", "409 Conflict", "503 Service Unavailable"):
        check(w in raw, "the handler answers %s somewhere (§6)" % w)

    # and the net side: init runs after the page's own tables and before the seal, and the
    # cap came back down to the pre-gal3 figure with the raw table gone.
    net = open(P("main", "net", "orb_net.c")).read()
    check('#include "orb_photo_http.h"' in net, "orb_net.c includes the gallery's routes")
    check("orb_photo_http_register" not in net,
          "the raw-httpd register call is gone from orb_net.c (gal3-6)")
    def net_order(t):                                          # the boot line, as one rule
        try:
            return (t.index("orb_page_init();") < t.index("orb_photo_http_init();")
                    < t.index("orb_page_seal();"))
        except ValueError:
            return False
    check(net_order(net),
          "orb_net.c boots the gallery after the page's tables and before the seal (§3.4)")
    after_seal = net.replace("    orb_photo_http_init();\n", "").replace(
                   "orb_page_seal();", "orb_page_seal();\n    orb_photo_http_init();", 1)
    check(not net_order(after_seal),
          "the order pin bites: init after the seal leaves the gallery out (§3.4)")
    check(not net_order(net.replace("    orb_photo_http_init();\n", "")),
          "the order pin bites: an orb_net.c that never calls init leaves the gallery out")
    cap = int(re.search(r"max_uri_handlers\s*=\s*(\d+)", net).group(1))
    # 96 since the integration-9 merge: K2's eight rows beside gal5's four (88 textual); 104
    # since the v1.9.0 merge, whose 96 textual rows reached the old ceiling; 112 since v1.9.16's
    # studio and apps/perms pairs.
    check(cap == 112, "max_uri_handlers is 112 with the gallery off httpd's table (got %d)" % cap)
    check(net.count('{ .uri = "') <= cap,
          "orb_net.c's own table fits its cap (%d in %d)" % (net.count('{ .uri = "'), cap))


def ck_tzcount(tmp):
    """gal3-6: host_tz_test.py's cap count is orb_net.c only again — registry rows take no
    httpd slot. The proof runs the cap test over a scratch tree whose cap is exactly its own
    row count and whose gallery file is the OLD shape with eight raw rows: counting those
    rows again would fail the scratch, and the shipped count must pass it."""
    import shutil
    t = os.path.join(tmp, "tzcount")
    os.makedirs(os.path.join(t, "main", "net"), exist_ok=True)
    os.makedirs(os.path.join(t, "main", "gallery"), exist_ok=True)
    net = open(P("main", "net", "orb_net.c")).read()
    n = net.count('{ .uri = "')
    old = re.sub(r"max_uri_handlers\s*=\s*\d+",
                 "max_uri_handlers  = %d" % n, net, count=1)
    check(old != net, "orb_net.c carries the cap the count test can move")
    with open(os.path.join(t, "main", "net", "orb_net.c"), "w") as f:
        f.write(old)
    gal_old = "\n".join(
        "        { .uri = \"/api/v1/apps/album_app/%s\", .method = HTTP_GET, .handler = h_x }," % p
        for p in ("list", "preview", "cropjpg", "orig", "add", "crop", "delete", "delete-all"))
    with open(os.path.join(t, "main", "gallery", "orb_photo_http.c"), "w") as f:
        f.write(gal_old)                                       # the shape gal3-6 removed
    r = subprocess.run([sys.executable, P("tools", "host_tz_test.py"), "--src",
                        os.path.join(t, "main", "net", "orb_net.c")],
                       capture_output=True, text=True, timeout=600)
    check(r.returncode == 0 and "FAIL routes" not in r.stdout,
          "the cap test counts orb_net.c alone: eight raw rows across the file take no slot "
          "(rc %d, out: %r)" % (r.returncode, r.stdout.strip().splitlines()[-1:]))


MUTATIONS2 = [
    ("§71: the route window skips the claim",
     "    const esp_err_t c = orb_photo_claim(slug);", "    const esp_err_t c = ESP_OK;"),
    ("§71: a route builds its folder from another app's slug",
     "    if (!orb_photo_tree_dir(out, ORB_PHOTO_TREE_DIR_MAX, gal_rslug(), part)) out[0] = '\\0';",
     "    if (!orb_photo_tree_dir(out, ORB_PHOTO_TREE_DIR_MAX, \"pb\", part)) out[0] = '\\0';"),
    ("§71: the claim is not given back",
     "    const esp_err_t e = handler(req);\n    orb_photo_unclaim();", "    const esp_err_t e = handler(req);"),
    ("§71: a refused claim runs the handler anyway",
     "    if (c == ESP_ERR_INVALID_STATE)\n        return gal_refuse(req, \"409 Conflict\"",
     "    if (c == 12345)\n        return gal_refuse(req, \"409 Conflict\""),
    ("§71: the root album is the literal Gallery",
     "    return (a != NULL && a->title != NULL && a->title[0]) ? a->title : \"Photos\";",
     "    (void)a;\n    return \"Gallery\";"),
    ("§71: delete-all counts the engine's own folders as kept",
     "                if (di == 0 && orb_photo_tree_engine_dir(gal_batch[i]))\n                    continue;",
     "                if (0)\n                    continue;"),
    ("thumb serves the preview's file (ruling 29's 18 KB becomes 80-195 KB again)",
     '    const esp_err_t r = gal_serve_cached(req, canon, ".th", "application/octet-stream",',
     '    const esp_err_t r = gal_serve_cached(req, canon, ".jpg", "application/octet-stream",'),
    ("gal8-2: a v'd thumbnail is no-store after all (the browser keeps nothing)",
     '    gal_cache = keep ? GAL_CC_KEEP : "no-store";', '    gal_cache = keep ? "no-store" : "no-store";'),
    ("gal8-2: the stream ignores the route's cache line",
     '            httpd_resp_set_hdr(req, "Cache-Control", gal_cache);\n            httpd_resp_set_hdr(req, "X-Content-Type',
     '            httpd_resp_set_hdr(req, "Cache-Control", "no-store");\n            httpd_resp_set_hdr(req, "X-Content-Type'),
    ("gal8-2: every thumbnail is kept, v or not",
     "    const bool keep = gal_q_raw(query, \"v\", v, sizeof v) == 1 && v[0] != '\\0';",
     "    const bool keep = true; (void)v;"),
    ("gal8-2: an empty v is kept",
     "    const bool keep = gal_q_raw(query, \"v\", v, sizeof v) == 1 && v[0] != '\\0';",
     "    const bool keep = gal_q_raw(query, \"v\", v, sizeof v) == 1;"),
    ("gal8-2: a v given twice (or too long) is kept",
     "    const bool keep = gal_q_raw(query, \"v\", v, sizeof v) == 1 && v[0] != '\\0';",
     "    const bool keep = gal_q_raw(query, \"v\", v, sizeof v) != 0 && v[0] != '\\0';"),
    ("gal8-2: the keep is never put back, so the next image route is kept too",
     '    gal_cache = "no-store";\n    return r;', '    return r;'),
    ("gal8-2: the keep is set before the gate, and a refused request leaves it for the next",
     '    if (!gal_card_gate(req)) return gal_after();\n    gal_cache = keep ? GAL_CC_KEEP : "no-store";',
     '    gal_cache = keep ? GAL_CC_KEEP : "no-store";\n    if (!gal_card_gate(req)) return gal_after();'),
    ("gal8-2: the keep line drops immutable",
     '#define GAL_CC_KEEP "private, max-age=31536000, immutable"',
     '#define GAL_CC_KEEP "private, max-age=31536000"'),
    ("the query's verdicts are all dropped",
     "    const esp_err_t q = httpd_req_get_url_query_str(req, gal_q, sizeof gal_q);",
     "    const esp_err_t q = (void)httpd_req_get_url_query_str(req, gal_q, sizeof gal_q), 0;"),
    ("no '?' is treated as a long query again",
     "    if (q == ESP_ERR_NOT_FOUND) {",
     "    if (q == ESP_ERR_HTTPD_RESULT_TRUNC) {"),
    ("truncation answers like any other refusal, not 414",
     r'''        gal_refuse(req, "414 Request-URI Too Long", "{\"error\":\"the query is too long\"}", 0);''',
     r'''        gal_refuse(req, "400 Bad Request", "{\"error\":\"bad request\"}", 0);'''),
    ("a request-line error nobody maps goes unrefused",
     r'''    if (q != ESP_OK) {
        gal_refuse(req, "400 Bad Request", "{\"error\":\"bad request\"}", 0);
        return NULL;
    }''',
     r'''    if (q != ESP_OK) {
        return gal_q;
    }'''),
    ("the seam answers false",
     "(void)req; return true;", "(void)req; return false;"),
    ("gate: the mount check is dropped",
     "if (orb_sd_ensure_mounted() != ESP_OK || !orb_sd_mounted()) {", "if (false) {"),
    ("gate: the write work is ignored",
     "if (orb_jobs_busy() || orb_theme_upload_busy()) {", "if (false) {"),
    ("the stream's terminator is dropped",
     "    return httpd_resp_send_chunk(req, NULL, 0);  /* the terminator */",
     "    return ESP_OK;"),
    ("a piece is bigger than the rule",
     "#define GAL_PIECE 32768", "#define GAL_PIECE 65536"),
    ("the send rides inside the hold",
     r'''        orb_sd_lock();
        const ssize_t got = read(fd, buf, GAL_PIECE);
        orb_sd_unlock();
        if (got == 0) break;                     /* the card says EOF; the size lied: end here */
        if (got < 0) { read_fail = true; break; }
''',
     r'''        orb_sd_lock();
        const ssize_t got = read(fd, buf, GAL_PIECE);
        if (got == 0) { orb_sd_unlock(); break; }
        if (got < 0) { orb_sd_unlock(); read_fail = true; break; }
'''),
    ("the key comes from the generation, not the stat",
     "    char key[ORB_GAL_KEY_HEX + 1];\n    gal_key(name, (uint32_t)st.st_size, key);\n    char cache[64];",
     "    char key[ORB_GAL_KEY_HEX + 1];\n    gal_key(name, orb_photo_gen(), key);\n    char cache[64];"),
    ("the mid-stream read error still answers 500",
     "    if (read_fail) {\n        if (!sent_any)", "    if (read_fail) {\n        if (true)"),
    ("preview's missing sentence becomes crop's",
     r'''"{\"error\":\"no preview for that photo yet\"}");''',
     r'''"{\"error\":\"no crop image for that photo yet\"}");'''),
    ("cropjpg's missing sentence becomes preview's",
     r'''"{\"error\":\"no crop image for that photo yet\"}");''',
     r'''"{\"error\":\"no preview for that photo yet\"}");'''),
    ("orig types everything image/jpeg",
     'gal_stream_file(req, path, jpeg ? "image/jpeg" : "application/octet-stream",',
     'gal_stream_file(req, path, "image/jpeg",'),
    ("the image routes lose nosniff",
     r'''            httpd_resp_set_hdr(req, "Cache-Control", gal_cache);
            httpd_resp_set_hdr(req, "X-Content-Type-Options", "nosniff");
        }''',
     r'''            httpd_resp_set_hdr(req, "Cache-Control", gal_cache);
        }'''),
    ("the list's flush never fires",
     "if (n == 0 && used > 0) {", "if (false && used > 0) {"),
    ("the snapshot takes four rows, not the cap",
     "        const int n = orb_photo_rows(rows, want);", "        const int n = orb_photo_rows(rows, want < 4 ? want : 4);"),
    ("the snapshot's block is sized to the index, then read short",
     "            *got = n < want ? n : want;", "            *got = n < want ? n : want - 1;"),
    ("the crops table is never joined",
     "gal_crops_lookup(ents, ncrops, rows[i].name)", "NULL"),
    ("the head's cap field lies",
     "count, ORB_GAL_MAX_FILES, orb_photo_unnamed(), orb_photo_gen());",
     "count, 0, orb_photo_unnamed(), orb_photo_gen());"),
    ("the registry's refusal of the whole table is swallowed",
     "    if (rc != ESP_OK)\n        ESP_LOGE(TAG, \"photo routes add: %s\", esp_err_to_name(rc));\n    return rc;",
     "    (void)rc;\n    return ESP_OK;"),
    ("one table row never goes up",
     "    { \"orig\",       HTTP_GET,  h_gal_orig_r },\n", ""),
    ("orig gates before it judges the name",
     r'''    if (!gal_name(req, query, name)) return gal_after();
    char canon[ORB_GAL_NAME_MAX];
    orb_photo_canon_name(name, canon);
    if (!gal_card_gate(req)) return gal_after();

    char path[ORB_GAL_NAME_MAX + 48];
    if (snprintf(path, sizeof path, "%s/%s", GAL_ORIG(), canon) < 0)
        return gal_err(req, "400 Bad Request", "{\"error\":\"not a photo name\"}");
    const size_t l = strlen(canon);''',
     r'''    if (!gal_card_gate(req)) return gal_after();
    if (!gal_name(req, query, name)) return gal_after();
    char canon[ORB_GAL_NAME_MAX];
    orb_photo_canon_name(name, canon);

    char path[ORB_GAL_NAME_MAX + 48];
    if (snprintf(path, sizeof path, "%s/%s", GAL_ORIG(), canon) < 0)
        return gal_err(req, "400 Bad Request", "{\"error\":\"not a photo name\"}");
    const size_t l = strlen(canon);'''),
    ("the refused declared write answers a stranger's body",
     "    if (!orb_sd_write_begin()) {\n        gal_refuse(req, \"503 Service Unavailable\",\n                   \"{\\\"error\\\":\\\"the card is busy\\\",\\\"retry\\\":\\\"later\\\"}\", 0);",
     "    if (!orb_sd_write_begin()) {\n        gal_refuse(req, \"503 Service Unavailable\",\n                   \"{\\\"error\\\":\\\"try again\\\"}\", 0);"),
    ("the list's card answer is spelled wrong",
     r'''"{\"card\":\"ok\",\"count\":%d''',
     r'''"{\"card\":\"mounted\",\"count\":%d'''),
    # ---- gal3-5: the write routes' own rules, one mutant per rule the design states.
    ("add accepts any name the read routes accept, not an upload name",
     "    if (!gal_upload_name_ok(name))", "    if (false)"),
    ("add's body gate is told the wrong cap",
     "    const gal_body_t bg = gal_body_gate(clen, te, cap);",
     "    const gal_body_t bg = gal_body_gate(clen, te, GAL_PIECE);"),
    ("preview's key comes from the declared length, not from the card",
     "        gal_key(name, (uint32_t)st.st_size, key);\n    }",
     "        gal_key(name, (uint32_t)clen, key);\n    }"),
    ("the free-space floor is not checked",
     "    if (freeb < clen + (8ull << 20))", "    if (false)"),
    ("the JPEG head is never judged",
     "            if (!gal_jpeg_head_ok((const uint8_t *)buf, fill)) { aborted = 2; break; }",
     "            head = true;"),
    ("a body of two bytes is filed as a JPEG",
     "    if (!aborted && !head) aborted = 2;", "    (void)head;"),
    ("the write runs with the card unlocked",
     "            orb_sd_lock();\n            orb_sd_note_write();", "            orb_sd_note_write();"),
    ("one write carries the whole body, however long",
     "        if (fill == GAL_PIECE || got == clen) {", "        if (got == clen) {"),
    ("the commit renames over a name the card already holds",
     "            if (!fresh) unlink(target);", "            (void)fresh;"),
    ("the commit never looks again for the USB host's file",
     "        if (fresh && stat(target, &s) == 0 && S_ISREG(s.st_mode)) {",
     "        if ((void)s, false) {"),
    ("every part queues, not only the crop",
     "    if (part == GAL_PART_CROP) queued = (orb_photo_request(name) == ESP_OK);",
     "    queued = (orb_photo_request(name) == ESP_OK);"),
    ("the crop POST never queues",
     "    const bool queued = (orb_photo_request(canon) == ESP_OK);", "    const bool queued = false;"),
    ("crop saves an auto body as numbers",
     "    const esp_err_t se = orb_photo_crop_save(canon, (cb == GAL_CB_AUTO) ? NULL : &crop, 2000);",
     "    const esp_err_t se = orb_photo_crop_save(canon, &crop, 2000);"),
    ("crop trusts the body's size instead of the file's",
     "    if (crop.size != (uint32_t)st.st_size)", "    if (false)"),
    ("crop answers a rotation of its own choosing",
     "esc, (double)crop.cx, (double)crop.cy, (double)crop.zoom, crop.rot,",
     "esc, (double)crop.cx, (double)crop.cy, (double)crop.zoom, 0,"),
    ("delete trusts the served index's key alone",
     "    if (orb_photo_row_by_name(canon, &row) && strcmp(row.key, key) != 0)", "    if (false)"),
    ("delete counts the unlink it tried, not the one that worked",
     "    const int ue = (unlink(path) == 0) ? 0 : errno;", "    unlink(path);\n    const int ue = 0;"),
    ("delete goes on clearing caches after the card refused the unlink",
     "    const int ue = (unlink(path) == 0) ? 0 : errno;", "    const int ue = 0;"),
    ("the refused delete forgets to resume the worker",
     "        ESP_LOGE(TAG, \"delete %s: unlink: %s\", canon, strerror(ue));\n        orb_photo_resume();",
     "        ESP_LOGE(TAG, \"delete %s: unlink: %s\", canon, strerror(ue));"),
    ("a directory in Photos/ answers the delete's unlink instead of a 404",
     "    const bool have = (stat(path, &st) == 0 && S_ISREG(st.st_mode));\n"
     "    orb_sd_unlock();\n    if (!have) {                                            /* a stale row may stand: refresh it */",
     "    const bool have = (stat(path, &st) == 0);\n"
     "    orb_sd_unlock();\n    if (!have) {                                            /* a stale row may stand: refresh it */"),
    ("delete leaves one cache file type out",
     '    static const char *const ext[5] = { ".disc", ".peek", ".th", ".jpg", ".crop.jpg" };',
     '    static const char *const ext[4] = { ".disc", ".peek", ".th", ".jpg" };'),
    ("delete answers without clearing the crop row",
     "    const esp_err_t ce = orb_photo_crop_save(canon, NULL, 2000);",
     "    const esp_err_t ce = ESP_OK;"),
    ("a quiesce that timed out is never resumed",
     "    if (orb_photo_quiesce(canon, 3000) == ESP_ERR_TIMEOUT) {\n        orb_photo_resume();",
     "    if (orb_photo_quiesce(canon, 3000) == ESP_ERR_TIMEOUT) {"),
    ("delete's 404 leaves the stale row standing",
     "    if (!have) {                                            "
     "/* a stale row may stand: refresh it */\n        orb_photo_invalidate();",
     "    if (!have) {"),
    ("delete-all quiesces no photo at all",
     "    if (orb_photo_quiesce(NULL, 5000) == ESP_ERR_TIMEOUT) {", "    if (false) {"),
    ("delete-all has no wall budget",
     "    const int64_t deadline = esp_timer_get_time() + 4000000;",
     "    const int64_t deadline = INT64_MAX;"),
    ("delete-all runs out of its time and still says deleted",
     "                if (did && esp_timer_get_time() >= deadline) { more = true; break; }",
     "                (void)deadline;"),
    ("delete-all removes a name the photo rule refuses",
     "                const bool ok = (di != 0) || gal_photo_name_ok(gal_batch[i]);",
     "                const bool ok = true;"),
    ("delete-all removes a directory it finds in Photos/",
     "                if (reg && ok) { if (unlink(p) == 0) went = true; else ue = errno; }\n"
     "                else { keep = true; }",
     "                if ((void)reg, ok) { if (unlink(p) == 0) went = true; else ue = 0; }\n"
     "                else { keep = true; }"),
    ("delete-all counts a refused unlink as deleted",
     "                if (reg && ok) { if (unlink(p) == 0) went = true; else ue = errno; }\n"
     "                else { keep = true; }",
     "                if (reg && ok) { went = true; }\n"
     "                else { keep = true; }"),
    ("delete-all's failed count is decoration",
     "                if (ue != 0) {", "                if (false && ue != 0) {"),
    ("delete-all's answer drops the failed count",
     r'''\"state\":\"more\",\"photos\":%d,\"cache\":%d,\"kept\":%d,\"failed\":%d''',
     r'''\"state\":\"more\",\"photos\":%d,\"cache\":%d,\"kept\":%d'''),
    ("delete-all keeps reading batches past its budget",
     "            if (drained || more) break;", "            if (drained) break;"),
    ("delete-all's readdir batch is unbounded",
     "            while (seen < ORB_GAL_WALK_BATCH && gal_next_name(d, gal_batch[seen], ORB_GAL_NAME_MAX))",
     "            while (seen < ORB_GAL_MAX_FILES && gal_next_name(d, gal_batch[seen], ORB_GAL_NAME_MAX))"),
    ("delete-all resumes over a call the page has not finished",
     "        return gal_err(req, \"200 OK\", body);                "
     "/* no resume, no invalidate: call again */",
     "        orb_photo_invalidate();\n        orb_photo_resume();\n"
     "        return gal_err(req, \"200 OK\", body);"),
    # ---- gal3-5's own named list: one mutant per rule §7 and §8 state about the writes.
    ("add refuses no chunked body",
     '    const bool te = httpd_req_get_hdr_value_len(req, "Transfer-Encoding") > 0;\n'
     '    const gal_body_t bg = gal_body_gate(clen, te, cap);',
     '    const bool te = false;\n'
     '    const gal_body_t bg = gal_body_gate(clen, te, cap);'),
    ("crop refuses no chunked body",
     '    const bool te = httpd_req_get_hdr_value_len(req, "Transfer-Encoding") > 0;\n'
     '    const gal_body_t bg = gal_body_gate(clen, te, GAL_CROP_BODY_MAX);',
     '    const bool te = false;\n'
     '    const gal_body_t bg = gal_body_gate(clen, te, GAL_CROP_BODY_MAX);'),
    ("the byte count trusts content_len instead of what recv sent",
     '        fill += (size_t)r;\n        got += (size_t)r;',
     '        fill += (size_t)r;\n        got += want;'),
    ("the abort closes the temp and leaves it on the card",
     '    orb_sd_lock();\n    close(fd);\n    unlink(temp);\n    orb_sd_unlock();',
     '    orb_sd_lock();\n    close(fd);\n    (void)temp;\n    orb_sd_unlock();'),
    ("the commit swallows a close the card refused",
     "    if (close(fd) != 0) {\n        unlink(temp);\n        out = ESP_FAIL;",
     "    if (false) {\n        unlink(temp);\n        out = ESP_FAIL;"),
    ("a short write is called the card's fault, not the card's fullness",
     "                aerrno = (w < 0 && we != 0) ? we : ENOSPC;",
     "                aerrno = we;"),
    ("the write's verdict trusts errno left standing",
     "            errno = 0;\n            const ssize_t w = write(fd, buf, fill);",
     "            const ssize_t w = write(fd, buf, fill);"),
    ("the commit runs before the body's last byte is written",
     '        if (fill == GAL_PIECE || got == clen) {',
     '        if (fill == GAL_PIECE) {'),
    ("orig's early exists check is gone",
     '    if (part == GAL_PART_ORIG) {\n        if (have)',
     '    if (part == GAL_PART_ORIG) {\n        if (false)'),
    ("the crop POST queues before it saves the row",
     '    const esp_err_t se = orb_photo_crop_save(canon, (cb == GAL_CB_AUTO) ? NULL : &crop, 2000);',
     '    orb_photo_request(canon);\n'
     '    const esp_err_t se = orb_photo_crop_save(canon, (cb == GAL_CB_AUTO) ? NULL : &crop, 2000);'),
    ("delete never asks the worker to stand aside",
     '    if (orb_photo_quiesce(canon, 3000) == ESP_ERR_TIMEOUT) {', '    if (false) {'),
    ("a cache unlink is handed a prefix of the key",
     '        if (!orb_photo_cache_path(gal_rslug(), key, ext[i], path, sizeof path)) continue;',
     '        char pfx[ORB_GAL_KEY_HEX + 1] = "";\n        snprintf(pfx, sizeof pfx, "%.8s", key);\n'
     '        if (!orb_photo_cache_path(gal_rslug(), pfx, ext[i], path, sizeof path)) continue;'),
    ("the recv runs inside the write hold",
     '        const int r = httpd_req_recv(req, buf + fill, want);',
     '        orb_sd_lock();\n        const int r = httpd_req_recv(req, buf + fill, want);\n'
     '        orb_sd_unlock();'),
    ("the refusal with a body in the pipe forgets the reset",
     "    if (left > GAL_DRAIN_MAX) {", "    if (false) {"),
    ("the upload never gives its declared write back (USB disk stays locked out)",
     "    const esp_err_t r = gal_add_body(req);\n    orb_sd_write_end();", "    const esp_err_t r = gal_add_body(req);"),
    ("the upload ignores a USB press that already won",
     "    if (!orb_sd_write_begin()) {\n        gal_refuse(req, \"503 Service Unavailable\",\n",
     "    if (!orb_sd_write_begin() && 0) {\n        gal_refuse(req, \"503 Service Unavailable\",\n"),
    ("a helper's cut still answers ESP_OK (httpd then drains the 16 MB)",
     "    return cut ? ESP_FAIL : ESP_OK;", "    return cut ? ESP_OK : ESP_OK;"),
    ("a cut is forgotten before the helper's caller reads it",
     "        gal_cut = true;\n", "\n"),
    ("the refusal with a short body in the pipe never drains it",
     "    while (left > 0) {", "    while (0 && left > 0) {"),
    ("the drain answers nothing at all",
     "    const esp_err_t sent = gal_err(req, status, body);",
     "    const esp_err_t sent = ESP_OK;"),
    # ---- gal3-7: the door every route that names an existing photo goes through (ruling 20) ----
    ("preview keys the bytes handed, so a folded name 404s over its own (c)",
     r'''    return gal_serve_cached(req, canon, ".jpg", "image/jpeg",''',
     r'''    return gal_serve_cached(req, name, ".jpg", "image/jpeg",'''),
    ("cropjpg keys the bytes handed, and answers its 404 for a photo that is there",
     r'''    if (!gal_card_gate(req)) return gal_after();
    return gal_serve_cached(req, canon, ".crop.jpg",''',
     r'''    if (!gal_card_gate(req)) return gal_after();
    return gal_serve_cached(req, name, ".crop.jpg",'''),
    ("crop writes its row under the bytes handed, where the list will never look",
     "    const esp_err_t se = orb_photo_crop_save(canon, (cb == GAL_CB_AUTO) ? NULL : &crop, 2000);",
     "    const esp_err_t se = orb_photo_crop_save(name, (cb == GAL_CB_AUTO) ? NULL : &crop, 2000);"),
    ("crop queues the bytes handed, so the index gains a second row for one file",
     "    const bool queued = (orb_photo_request(canon) == ESP_OK);",
     "    const bool queued = (orb_photo_request(name) == ESP_OK);"),
    ("delete never asks the index how the card spells the name",
     r'''    orb_photo_canon_name(name, canon);                  /* its path, its key, its crop row, its
                                                           hush, and the name in the answer */''',
     '    snprintf(canon, sizeof canon, "%s", name);          /* the door is gone: bytes handed */'),
    ("delete canonicalises and then unlinks the caches of the key of what it was handed",
     "    char key[ORB_GAL_KEY_HEX + 1];\n    gal_key(canon, (uint32_t)st.st_size, key);",
     "    char key[ORB_GAL_KEY_HEX + 1];\n    gal_key(name, (uint32_t)st.st_size, key);"),
    ("add canonicalises the file it is about to create",
     r'''    char name[ORB_GAL_NAME_MAX];
    if (!gal_name(req, query, name)) return gal_after();
    if (!gal_upload_name_ok(name))''',
     r'''    char name[ORB_GAL_NAME_MAX];
    if (!gal_name(req, query, name)) return gal_after();
    char g7canon[ORB_GAL_NAME_MAX];
    orb_photo_canon_name(name, g7canon);
    memcpy(name, g7canon, sizeof name);
    if (!gal_upload_name_ok(name))'''),
    # ---- gal7-4: the five the spec names, and the sentences the routes must keep.
    ("the trans validator clamps to hard cut instead of refusing",
     r'''        *own = "bad_trans";''',
     r'''        w = 0; goto land; (void)"bad_trans";'''),
    ("the album count check is dropped: an index past the table is written anyway",
     r'''            if (cnt < 0 || w >= cnt) {''',
     r'''            if (cnt < 0) {'''),
    ("the album name lookup falls back to index 0 instead of refusing",
     r'''            w = gal_album_by_name(v->str);
            if (w < 0) {''',
     r'''            w = gal_album_by_name(v->str); if (w < 0) w = 0;
            if (w < -1) {'''),
    ("the settings answer echoes instead of re-reading the state",
     r'''    return gal_err(req, "200 OK", gal_state);
}

/* ---- gal8-3: albums managed''',
     r'''    return gal_err(req, "200 OK", "{\"state\":\"set\"}");
}

/* ---- gal8-3: albums managed'''),
    ("next_in_ms is computed while paused: the -1 loses its first case",
     r'''    if (paused || !orb_sd_mounted()) return -1;''',
     r'''    if (!orb_sd_mounted()) return -1;'''),
    ("a table row without its handler: state dispatches to the list's payload",
     r'''    { "state",      HTTP_GET,  h_gal_state_r },''',
     r'''    { "state",      HTTP_GET,  h_gal_list_r },'''),
    ("the absent folder's refusal is downgraded from the table's 404",
     r'''                *status = "404 Not Found";''',
     r'''                *status = "400 Bad Request";'''),
    ("the body cap answers 413 where the route promises bad_body in a 400",
     r'''        return gal_refuse(req, "400 Bad Request", "{\"error\":\"bad_body\"}", 0);''',
     r'''        return gal_refuse(req, "413 Payload Too Large", "{\"error\":\"too large\"}", 0);'''),
    ("the stream loop stops renewing the page card (ruling 28 revised)",
     "        orb_photo_page_card();\n        orb_sd_lock();\n        const ssize_t got = read(fd,",
     "        orb_sd_lock();\n        const ssize_t got = read(fd,"),
    ("the upload's body loop stops renewing the page card (ruling 28 revised)",
     "            orb_photo_page_card();\n            orb_sd_lock();",
     "            orb_sd_lock();"),
    # ---- gal8-3: the album routes ----
    ("album routes: no declared write (the USB lock-out no longer covers them)",
     "static esp_err_t gal_ab_route(httpd_req_t *req, int route)\n{\n    if (!orb_sd_write_begin()) {",
     "static esp_err_t gal_ab_route(httpd_req_t *req, int route)\n{\n    if (0) {"),
    ("album routes: the declared write is never ended",
     "    const esp_err_t r = gal_ab_body(req, route);\n    orb_sd_write_end();",
     "    const esp_err_t r = gal_ab_body(req, route);"),
    ("album routes: the root album is judged as a bad name, not refused as the root",
     '        if (b.name[0] == \'\\0\') return gal_ab_no(req, "400 Bad Request", "root album", clen);\n', ""),
    ("album routes: an album name skips ruling 20's rule",
     '        if (!gal_photo_name_ok(b.name)) return gal_ab_no(req, "400 Bad Request", "bad name", clen);\n    } else if (route == GAB_RENAME) {',
     '    } else if (route == GAB_RENAME) {'),
    ("album-rename: its target name skips the rule",
     "        if (!gal_photo_name_ok(b.from) || !gal_photo_name_ok(b.to))",
     "        if (!gal_photo_name_ok(b.from))"),
    ("photo routes: an album half skips the rule",
     "            (b.to[0] != '\\0' && !gal_photo_name_ok(b.to)))",
     "            0)"),
    ("photo routes: from == to is left to the card",
     '        if (gal_ab_same(b.from, b.to)) return gal_ab_no(req, "409 Conflict", "same album", clen);\n', ""),
    ("album routes: no card gate",
     "    if (!gal_card_gate(req)) return gal_after();\n    if (orb_photo_quiesce(NULL, GAL_AB_HUSH_MS)",
     "    if (orb_photo_quiesce(NULL, GAL_AB_HUSH_MS)"),
    ("album routes: a worker that will not let go is not waited out",
     "    if (orb_photo_quiesce(NULL, GAL_AB_HUSH_MS) == ESP_ERR_TIMEOUT) {",
     "    if (orb_photo_quiesce(NULL, GAL_AB_HUSH_MS) == ESP_ERR_TIMEOUT && 0) {"),
    ("album routes: the hush is never lifted",
     "    }\n    orb_photo_resume();\n    return out;\n}", "    }\n    return out;\n}"),
    ("the card lookup stops folding case (FAT's two spellings become two names)",
     "            if (!gal_ab_same(de->d_name, want)) continue;",
     "            if (strcmp(de->d_name, want) != 0) continue;"),
    ("the card lookup takes any kind for any ask",
     "            if (kind != GAB_ANY && k != kind) continue;",
     "            if (kind != GAB_ANY && k != kind && 0) continue;"),
    ("album-create: Gallery is creatable beside the root",
     '    if (f > 0 || gal_ab_same(b->name, gal_root_name()))      /* the root has the app\'s name already */',
     '    if (f > 0)'),
    ("album-create: the sixteenth slot is not the last",
     "    if (orb_photo_album_count() >= (int32_t)ORB_GAL_ALBUM_MAX)",
     "    if (orb_photo_album_count() > (int32_t)ORB_GAL_ALBUM_MAX)"),
    ("album-create: the index is never told",
     "    gal_ab_index(GAL_EDIT_ALBUM_ADD, b->name, NULL);\n", ""),
    ("the walk is never queued after an album edit",
     "    if (ie != ESP_OK) ESP_LOGW(TAG, \"album edit %d (%s): index: %s\", op, a, esp_err_to_name(ie));\n    orb_photo_invalidate();",
     "    if (ie != ESP_OK) ESP_LOGW(TAG, \"album edit %d (%s): index: %s\", op, a, esp_err_to_name(ie));"),
    ("album-delete: the emptiness is left to rmdir",
     '    if (empty == 0) return gal_ab_no(req, "409 Conflict", "album not empty", got);\n', ""),
    ("album-delete: a folder filled under it answers 500",
     "    if (re == ENOTEMPTY || re == EEXIST)               /* filed between the listing and now */",
     "    if (re == EEXIST)"),
    ("album-rename: the clash is judged in one case only",
     "    const int t = gal_dir_find(GAL_ORIG(), b->to, GAB_ANY, clash);",
     "    const int t = 0; (void)clash;"),
    ("album-rename: a photo path the new name cannot hold is let through",
     "        if (!gal_photo_path(b->to, own[i].name + fl + 1, np)) {\n            heap_caps_free(own);",
     "        if (!gal_photo_path(b->to, own[i].name + fl + 1, np) && 0) {\n            heap_caps_free(own);"),
    ("album-rename: the caches stay under the old keys",
     "        if (!gal_cache_move(own[went].key, nkey)) ok = false;",
     "        (void)nkey;"),
    ("album-rename: the hold is not renewed per photo",
     "        (void)orb_photo_quiesce(NULL, 0);              /* renew the hold: a big album outlasts 15 s */\n", ""),
    ("album-rename: no undo of the photos that went before the failure",
     "            gal_cache_return(own[i].key, nkey);\n        }\n        heap_caps_free(own);",
     "        }\n        heap_caps_free(own);"),
    ("album-rename: a refused folder rename leaves the crops rows under the new name",
     "            if (re != 0 && orb_photo_crops_carry(GAL_EDIT_ALBUM_RENAME, b->to, from, 2000) != ESP_OK)",
     "            if (re != 0 && 0)"),
    ("album-rename: a refused crops carry is ignored",
     "        if (ce == ESP_OK) {\n            re = gal_ab_mv(opath, npath);",
     "        ce = ESP_OK;\n        if (ce == ESP_OK) {\n            re = gal_ab_mv(opath, npath);"),
    ("album-rename: the crops rows are never carried",
     "        ce = orb_photo_crops_carry(GAL_EDIT_ALBUM_RENAME, from, b->to, 2000);",
     "        ce = ESP_OK;"),
    ("a cache move does not clear a stale file at the new key (FAT will not replace it)",
     "        if (have) {\n            unlink(dst);\n            if (rename(src, dst) != 0) ok = false;",
     "        if (have) {\n            if (rename(src, dst) != 0) ok = false;"),
    ("a cache move is not page card work",
     "            !orb_photo_cache_path(gal_rslug(), to, GAL_KEY_EXT[i], dst, sizeof dst)) { ok = false; break; }\n        orb_photo_page_card();",
     "            !orb_photo_cache_path(gal_rslug(), to, GAL_KEY_EXT[i], dst, sizeof dst)) { ok = false; break; }"),
    ("a cache move that fails is not undone",
     "    if (!ok) gal_cache_return(from, to);\n", ""),
    ("an undo the card refuses leaves the file under the new key (no un-cache)",
     "        if (stat(dst, &st) == 0 && rename(dst, src) != 0) unlink(dst);",
     "        if (stat(dst, &st) == 0) (void)rename(dst, src);"),
    ("photo-move: the old key is the path's even when the row speaks for the bytes",
     "    if (orb_photo_row_by_name(sp, &row) && row.size == (uint32_t)st.st_size)",
     "    if (orb_photo_row_by_name(sp, &row) && 0)"),
    ("photo-move: the old key is the row's even when the bytes moved",
     "    if (orb_photo_row_by_name(sp, &row) && row.size == (uint32_t)st.st_size)",
     "    if (orb_photo_row_by_name(sp, &row))"),
    ("photo-move: the target's clash is not looked for",
     '    if (pc > 0) return gal_ab_no(req, "409 Conflict", "photo exists", got);\n', ""),
    ("photo-move: an album with no room for any name is let through",
     "    if (!gal_fit_leaf(to, name, 1, dleaf)) return gal_ab_no(req, \"400 Bad Request\", \"bad name\", got);\n    const bool fitted",
     "    (void)gal_fit_leaf(to, name, 1, dleaf);\n    const bool fitted"),
    ("photo-move: a crops carry that failed leaves the cache moved",
     "        if (ce != ESP_OK) {\n            gal_cache_return(okey, nkey);\n            return gal_ab_crops_no(req, ce, got);",
     "        if (ce != ESP_OK) {\n            return gal_ab_crops_no(req, ce, got);"),
    ("photo-move: a refused file rename keeps the crops row moved",
     "            if (orb_photo_crops_carry(GAL_EDIT_MOVE, dp, sp, 2000) != ESP_OK)",
     "            if (0)"),
    ("photo-move: a refused file rename leaves the cache under the new key",
     "                ESP_LOGW(TAG, \"move %s: its crops row stayed under %s\", sp, dp);\n            gal_cache_return(okey, nkey);",
     "                ESP_LOGW(TAG, \"move %s: its crops row stayed under %s\", sp, dp);"),
    ("photo-copy: the gallery's floor is not counted",
     "    uint64_t need = (uint64_t)st.st_size + ORB_GAL_FREE_MIN;",
     "    uint64_t need = (uint64_t)st.st_size;"),
    ("photo-copy: the cache files' bytes are not counted",
     "        if (stat(cp, &cs) == 0 && S_ISREG(cs.st_mode)) need += (uint64_t)cs.st_size;",
     "        if (stat(cp, &cs) == 0 && S_ISREG(cs.st_mode)) (void)need;"),
    ("photo-copy: a piece is not page card work",
     "    for (;;) {\n        orb_photo_page_card();\n        orb_sd_lock();\n        orb_sd_note_write();\n        const ssize_t got = read(in, buf, GAL_PIECE);",
     "    for (;;) {\n        orb_sd_lock();\n        orb_sd_note_write();\n        const ssize_t got = read(in, buf, GAL_PIECE);"),
    ("photo-copy: a failed copy leaves its temp",
     "    if (err == 0 && rename(tmp, dst) != 0) err = EIO;\n    if (err != 0) unlink(tmp);",
     "    if (err == 0 && rename(tmp, dst) != 0) err = EIO;"),
    ("photo-copy: a file filed at the target mid-copy is not seen at commit",
     "    if (err == 0 && stat(dst, &st) == 0) err = EEXIST;  /* a USB host or a race filed it first */\n",
     "    (void)st;\n"),
    ("photo-copy: a short write is a card error, not a full card",
     "        if (w != got) { err = (w < 0 && we != 0 && we != ENOSPC) ? EIO : ENOSPC; break; }",
     "        if (w != got) { (void)we; err = EIO; break; }"),
    ("photo-copy: a refused crops carry keeps the copy",
     "        heap_caps_free(buf);\n        gal_ab_rm(dpath);", "        heap_caps_free(buf);"),
    ("a route's own rename is not page card work",
     "{\n    orb_photo_page_card();\n    orb_sd_lock();\n    orb_sd_note_write();\n    const int e = rename(from, to)",
     "{\n    orb_sd_lock();\n    orb_sd_note_write();\n    const int e = rename(from, to)"),
    ("photo-copy: the cache files are not copied",
     "        if (hv && gal_copy_file(cs, cd, buf) != 0) cached = false;",
     "        (void)hv;"),
    ("photo-copy: a cache copy that failed is not un-cached",
     "    if (!cached) {                                      /* the un-cache: the pass converts it */",
     "    if (0) {"),
    ("photo-copy: an un-cached copy goes in READY",
     "    gal_ab_index(cached ? GAL_EDIT_COPY : GAL_EDIT_COPY_BARE, sp, dp);",
     "    gal_ab_index(GAL_EDIT_COPY, sp, dp);"),
    ("photo-copy: the crops row is not cloned",
     "    const esp_err_t ce = orb_photo_crops_carry(GAL_EDIT_COPY, sp, dp, 2000);",
     "    const esp_err_t ce = ESP_OK;"),
    ("gal8 upload: the album half used as the page spelled it, not as the card does",
     "        if (!gal_photo_path(album, leaf, name))       /* the card's spelling is never longer */",
     "        if (0)"),
    ("gal8 upload: a landed original is not listed until a pass walks it",
     "    if (part == GAL_PART_ORIG) (void)orb_photo_note_added(name, (uint32_t)clen);",
     ""),
    ("gal8 upload: every part is listed, not only the original",
     "    if (part == GAL_PART_ORIG) (void)orb_photo_note_added(name, (uint32_t)clen);",
     "    (void)orb_photo_note_added(name, (uint32_t)clen);"),
    ("gal8 state: the viewer asked by the registry index again",
     "orb_photos_ready(a->flash_slot)", "orb_photos_ready(orb_app_index_of(a))"),
    ("gal8 state: a shown index other than 0 is no word",
     "    if (c >= 0) return \"shown\";", "    if (c > 0) return \"none\";"),
    ("gal8 move: a name too long for the album is refused again",
     "    if (!gal_fit_leaf(to, name, 1, dleaf)) return gal_ab_no(req, \"400 Bad Request\", \"bad name\", got);\n    const bool fitted",
     "    if (!gal_fit_leaf(to, name, 1, dleaf) || strcmp(dleaf, name)) return gal_ab_no(req, \"400 Bad Request\", \"bad name\", got);\n    const bool fitted"),
    ("gal8 move: a cut name that meets another is refused instead of numbered",
     "    for (int k = 2; pc > 0 && k < 100; k++) {", "    for (int k = 2; pc > 0 && k < 2; k++) {"),
    ("gal8 upload: an album the card does not hold is not refused",
     "        if (fa == 0) return gal_refuse(req, \"404 Not Found\", \"{\\\"error\\\":\\\"no such album\\\"}\", 0);",
     ""),
]


def run_mutations2(tmp, exe):
    """every mutant of the handlers must bite, by the same rules as part 1's."""
    src = open(HTTP_C).read()
    caught = 0
    for label, old, new in MUTATIONS2:
        n = src.count(old)
        if n != 1:
            print("MISSED %s (the anchor appears %d times — the code moved)" % (label, n))
            continue
        err = fx_build(tmp, exe, http_src=src.replace(old, new, 1))
        if err is not None:
            caught += 1
            print("caught (compile)  %s\n        %s" % (label, err))
            continue
        reset()
        FIRST.clear()
        why = "the driver died on %s" % EXTRA.get("line", "?")
        try:
            f = FxD(exe)
            run_all2(f)
            f.close()
            why = "%d checks went red, first: %s%s" % (
                fails, FIRST["why"][:130],
                "" if not FIRST.get("line") else "  (at " + str(FIRST["line"])[:90] + ")")
        except BaseException:
            fails = 1                             # ASAN, or the pipe closing mid-answer
        if fails:
            caught += 1
            print("caught            %s — %s" % (label, why))
        else:
            print("MISSED            %s" % label)
    print("mutants caught %d/%d" % (caught, len(MUTATIONS2)))
    return 0 if caught == len(MUTATIONS2) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))