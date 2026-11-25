#!/usr/bin/env python3
"""host_boot_words_test.py — the boot overlay's words, held to the word file (v192 §2, BF29).

The stage sentences moved out of C literals and into main/net/words.en.json as the
orb.boot.* keys; main/display/orb_boot_words.c carries the same English as a compiled-in
table (the boot may not read a file it needs to show why it cannot read files), and
orb_boot_fold_ascii() makes whatever the file carries paintable by the 5x7 font. This
suite holds the three copies — the word file, the table, and the fold's output — in one
hand, the idiom of tools/host_err_words_test.py's MSGS/ERR_WHY drift check:

  1 the enum in orb_boot_words.h, the table in orb_boot_words.c and the orb.boot.* keys
    in words.en.json round-trip BOTH ways: one id, one key, one sentence, byte for byte,
    ids contiguous from 0, the upload FIRST/LAST aliases bracket exactly the upload.* rows;
  2 the SHIPPED fold, compiled here with host gcc behind a byte-exact driver, paints its
    rows: typographic set folded, one '?' per byte of every other non-ASCII sequence
    (malformed UTF-8 included, never read past its terminator — the driver runs under
    ASan when the toolchain has it, and a canary band after the string either way), the
    47-byte budget cut between characters, and pure printable ASCII passing through
    byte-identically on the uncopied fast path;
  3 every word folds inside the budget and to pure printable ASCII — the 5x7 font can
    paint all of them — and no caller of orb_boot_overlay() in the converted files hands
    the glass a bare stage literal again: only %.6s-composed lines may.

--mutations plants a changed sentence, a renamed slug, a lost key, a new key nobody
reads, an enum id with no row, a stage literal back in main.c, and a broken fold in the
C; each must fail.

Run:  python3 tools/host_boot_words_test.py [--mutations]
"""
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
H = "main/display/orb_boot_words.h"
C = "main/display/orb_boot_words.c"
WORDS = "main/net/words.en.json"
CALLERS = ("main/main.c", "main/sd/orb_sdw.c", "main/art/orb_theme.c", "main/net/orb_claim.c")

# ---- parsing the three copies ------------------------------------------------------

def c_string(lit):
    """Decode a C string literal (the subset the table uses: \", \\, plain UTF-8)."""
    body = re.fullmatch(r'"((?:[^"\\]|\\.)*)"', lit).group(1)
    out = bytearray()
    i = 0
    while i < len(body):
        ch = body[i]
        if ch == "\\":
            nxt = body[i + 1]
            if nxt == '"':
                out += b'"'
            elif nxt == "\\":
                out += b"\\"
            else:
                raise ValueError("unsupported escape \\%s" % nxt)
            i += 2
        else:
            out += ch.encode("utf-8")
            i += 1
    return bytes(out)


def parse_enum(text):
    """The enum's ids in declaration order (aliases aside): values ARE the positions."""
    body = re.search(r"typedef enum \{(.*?)\} orb_boot_word_id_t;", text, re.S).group(1)
    ids, aliases = [], {}
    for line in body.splitlines():
        line = line.strip()
        if not line or line.startswith("/*") or line.startswith("*"):
            continue
        m = re.match(r"(ORB_BOOT_[A-Z_]+) = (ORB_BOOT_[A-Z_]+),?$", line)
        if m:
            aliases[m.group(1)] = m.group(2)
            continue
        m = re.match(r"(ORB_BOOT_[A-Z_]+),?$", line)
        if m:
            ids.append(m.group(1))
    return ids, aliases


def parse_table(text):
    """[(enum id, slug bytes, sentence bytes)] in the table's designated order."""
    rows = []
    for m in re.finditer(r"\[(ORB_BOOT_[A-Z_]+)\]\s*=\s*\{\s*(\"(?:[^\"\\\\]|\\\\.)*\")\s*,\s*"
                         r"(\"(?:[^\"\\\\]|\\\\.)*\")\s*\}", text):
        rows.append((m.group(1), c_string(m.group(2)), c_string(m.group(3))))
    return rows


def parse_words(raw):
    """{key: sentence bytes} for the orb.boot.* entries of the word file."""
    data = json.loads(raw)
    return {k: v["text"].encode("utf-8") for k, v in data.items() if k.startswith("orb.boot.")}


# ---- the byte-exact driver for the shipped fold --------------------------------------

DRIVER = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "orb_boot_words.h"

static int hexd(const char *s, unsigned char *out, int max)
{
    int n = 0;
    while (*s && n < max) {
        unsigned v = 0;
        if (sscanf(s, "%2x", &v) != 1) return -1;
        out[n++] = (unsigned char)v;
        s += 2;
    }
    return n;
}

/* The painter, stubbed: orb_boot_overlay_word must hand orb_boot_overlay the
 * exact word bytes and its arguments, untouched — the real overlay folds and
 * throttles, and its own suite owns that half. */
static int g_paints;
static char g_stage[256];
static unsigned g_done, g_total, g_secs;
void orb_boot_overlay(const char *stage, uint32_t done, uint32_t total, uint32_t secs)
{
    g_paints++;
    strncpy(g_stage, stage ? stage : "", sizeof g_stage - 1);
    g_stage[sizeof g_stage - 1] = '\0';
    g_done = done;
    g_total = total;
    g_secs = secs;
}

int main(int argc, char **argv)
{
    if (argc >= 3 && strcmp(argv[1], "wordframe") == 0) {   /* delegate probe */
        g_paints = 0;
        g_stage[0] = '\0';
        orb_boot_overlay_word((orb_boot_word_id_t)atoi(argv[2]),
                              argc > 3 ? (uint32_t)strtoul(argv[3], 0, 0) : 0u,
                              argc > 4 ? (uint32_t)strtoul(argv[4], 0, 0) : 0u,
                              argc > 5 ? (uint32_t)strtoul(argv[5], 0, 0) : 0u);
        printf("%d|", g_paints);
        for (const char *p = g_stage; p && *p; p++) printf("%02x", (unsigned char)*p);
        printf("|%u|%u|%u\n", g_done, g_total, g_secs);
        return 0;
    }
    if (argc < 3) return 2;
    if (strcmp(argv[1], "word") == 0) {                     /* raw bytes of orb_boot_word */
        fputs(orb_boot_word((orb_boot_word_id_t)atoi(argv[2])), stdout);
        return 0;
    }
    unsigned char in[256];
    int n = hexd(argv[2], in, (int)sizeof in);
    if (n < 0) return 2;
    if (strcmp(argv[1], "fold") == 0) {
        /* exact-size allocation so ASan sees any read past the terminator; the
         * canary band after the string sees any write past it without ASan. */
        unsigned char *buf = malloc((size_t)n + 64);
        if (!buf) return 2;
        memset(buf, 0xAA, (size_t)n + 64);
        memcpy(buf, in, (size_t)n);
        buf[n] = '\0';
        size_t r = orb_boot_fold_ascii((char *)buf);
        /* In place, the fold only ever writes at or behind the byte it reads and
         * stops with its NUL at or before the original terminator: everything at
         * and past buf[n+1] must still be the canary fill. */
        int clean = buf[r] == '\0' && r <= (size_t)n;
        for (size_t i = (size_t)n + 1; i < (size_t)n + 64; i++)
            if (buf[i] != 0xAA) clean = 0;
        printf("OUT:");
        for (size_t i = 0; i < r; i++) printf("%02x", buf[i]);
        printf(" CANARY:%s\n", clean ? "ok" : "viol");
        free(buf);
        return 0;
    }
    if (strcmp(argv[1], "into") == 0) {
        const size_t dstsz = (size_t)atoi(argv[3]);
        unsigned char *src = malloc((size_t)n + 1);          /* exact: ASan guards reads */
        unsigned char *dst = malloc(dstsz);
        if (!src || !dst) return 2;
        memcpy(src, in, (size_t)n);
        src[n] = '\0';
        memset(dst, 0x55, dstsz);
        const char *r = orb_boot_fold_into((const char *)src, (char *)dst, dstsz);
        int issrc = (r == (const char *)src);
        printf(issrc ? "SRC\n" : "DST:");
        if (!issrc)
            for (const char *p = (const char *)dst; *p; p++) printf("%02x", (unsigned char)*p);
        free(src);
        free(dst);
        return 0;
    }
    return 2;
}
"""


def compile_driver(src_c, tmpdir, asan, src_h=None):
    cf = os.path.join(tmpdir, "drv.c")
    with open(cf, "w") as f:
        f.write(DRIVER)
    csf = os.path.join(tmpdir, "words.c")
    with open(csf, "w") as f:
        f.write(src_c)
    incs = ["-I", os.path.join(ROOT, "main", "display")]
    if src_h is not None:  # shadow the shipped header with a (mutated) copy
        hdir = tempfile.mkdtemp(dir=tmpdir)
        with open(os.path.join(hdir, "orb_boot_words.h"), "w") as f:
            f.write(src_h)
        incs = ["-I", hdir] + incs
    binp = os.path.join(tmpdir, "drv")
    cmd = ["gcc", "-std=gnu11", "-Wall", "-Wextra", "-Werror"] + incs + \
          ["-o", binp, cf, csf]
    if asan:
        cmd[1:1] = ["-fsanitize=address"]
    subprocess.run(cmd, check=True, capture_output=True)
    return binp


# ---- the rows the fold must paint -----------------------------------------------------

ELL, END, EMD = b"\xe2\x80\xa6", b"\xe2\x80\x93", b"\xe2\x80\x94"
LQO, RQO, LQC, RQC = b"\xe2\x80\x98", b"\xe2\x80\x99", b"\xe2\x80\x9c", b"\xe2\x80\x9d"

FOLD_ROWS = [
    ("ascii passes byte-identical", b"copying", b"copying"),
    ("every word char stays", b"Erasing the SD card123 .!-/", b"Erasing the SD card123 .!-/"),
    ("ellipsis folds to three dots", b"Erasing the SD card" + ELL, b"Erasing the SD card..."),
    ("updating usb sentence", b"Updating over USB" + ELL, b"Updating over USB..."),
    ("en dash to hyphen", b"a" + END + b"b", b"a-b"),
    ("em dash to hyphen", b"a" + EMD + b"b", b"a-b"),
    ("curly apostrophes", LQO + b"it" + RQO, b"'it'"),
    ("curly quotes", LQC + b"hi" + RQC, b'"hi"'),
    ("latin-1 accent: one ? per byte", b"\xc3\xa9", b"??"),
    ("no-break space: one ? per byte", b"\xc2\xa0", b"??"),
    ("cjk: one ? per byte", b"\xe4\xb8\xad", b"???"),
    ("emoji: one ? per byte", b"\xf0\x9f\x98\x80", b"????"),
    ("control byte becomes ?", b"a\nb", b"a?b"),
    ("tab becomes ?", b"\t", b"?"),
    ("truncated sequence, byte-wise, no overrun", b"AA\xe2\x80", b"AA??"),
    ("stray continuation byte", b"\x80", b"?"),
    ("overlong two-byte form", b"\xc0\x80", b"??"),
    ("surrogate half", b"\xed\xa0\x80", b"???"),
    ("illegal lead 0xFE", b"\xfe", b"?"),
    ("budget cuts 60 ascii to 47", b"A" * 60, b"A" * 47),
    ("budget drops a char that would not fit whole", b"A" * 46 + ELL, b"A" * 46),
    ("budget fits an exact 47", b"A" * 44 + ELL, b"A" * 44 + b"..."),
    ("budget drops a dash at 47", b"A" * 47 + EMD, b"A" * 47),
    ("budget fits a dash at 47", b"A" * 46 + EMD, b"A" * 46 + b"-"),
    ("empty stays empty", b"", b""),
]

# The words' own fold oracle: the ruled replacement set, for the delegation
# probe. (The words carry only printable ASCII and these sequences; the full
# byte-wise fold, including the '?' rule, is pinned by FOLD_ROWS against the
# compiled fold.)
FOLD_SET = ((ELL, b"..."), (END, b"-"), (EMD, b"-"), (LQO, b"'"), (RQO, b"'"), (LQC, b'"'),
            (RQC, b'"'))


def fold_oracle(data):
    for k, v in FOLD_SET:
        data = data.replace(k, v)
    return data


INTO_ROWS = [
    ("fast path hands back src, uncopied", b"storing", 48, "SRC"),
    ("empty is ascii too", b"", 8, "SRC"),
    ("non-ascii folds into dst", b"Updating over USB" + ELL, 48, b"Updating over USB..."),
    ("long ascii truncates to the budget", b"A" * 60, 48, b"A" * 47),
    ("a small dst cuts to its capacity", b"Updating over USB" + ELL, 12, b"Updating ov"),
]


def run_fold(binp, data):
    try:
        p = subprocess.run([binp, "fold", data.hex()], capture_output=True, timeout=30)
    except subprocess.TimeoutExpired:
        return None, False, "driver hung"
    if p.returncode != 0:
        return None, False, "driver rc=%d (%s)" % (p.returncode, p.stderr.decode()[:200])
    m = re.fullmatch(r"OUT:([0-9a-f]*) CANARY:(ok|viol)", p.stdout.decode().strip())
    if not m:
        return None, False, "driver said %r" % p.stdout.decode()[:80]
    return bytes.fromhex(m.group(1)), m.group(2) == "ok", None


def run_into(binp, data, dstsz):
    p = subprocess.run([binp, "into", data.hex(), str(dstsz)], capture_output=True, timeout=30)
    if p.returncode != 0:
        return None, "driver rc=%d" % p.returncode
    out = p.stdout.decode().strip()
    if out == "SRC":
        return "SRC", None
    if out.startswith("DST:"):
        return bytes.fromhex(out[4:]), None
    return None, "driver said %r" % out[:80]


def run_word(binp, i):
    p = subprocess.run([binp, "word", str(i)], capture_output=True, timeout=30)
    if p.returncode != 0:
        return None
    return p.stdout


def run_runtime(binp, rows, asan_note):
    """Fold rows, into rows, and the word table through the compiled driver. (ok, lines)."""
    fails, fold_ok = [], 0
    for name, src, want in FOLD_ROWS:
        got, clean, err = run_fold(binp, src)
        if err:
            fails.append("FAIL fold %s: %s" % (name, err))
        elif got != want:
            fails.append("FAIL fold %s: %r -> %r, want %r" % (name, src, got, want))
        elif not clean:
            fails.append("FAIL fold %s: the fold wrote past its string's end" % name)
        else:
            fold_ok += 1
    for name, src, dstsz, want in INTO_ROWS:
        got, err = run_into(binp, src, dstsz)
        if err:
            fails.append("FAIL into %s: %s" % (name, err))
        elif got != want:
            fails.append("FAIL into %s: %r at %d -> %r, want %r" % (name, src, dstsz, got, want))
    probes = [(i, rows[i][2]) for i in range(len(rows))] + \
             [(-1, b""), (len(rows), b""), (999, b""), (1 << 20, b"")]
    for i, want in probes:
        got = run_word(binp, i)
        if got is None:
            fails.append("FAIL word %d: the driver refused or orb_boot_word returned NULL" % i)
        elif got != want:
            fails.append("FAIL word %d -> %r, want %r" % (i, got, want))
    # orb_boot_overlay_word hands the painter the FOLDED word bytes and the
    # caller's figures untouched; an unknown id hands over "" (which the
    # painter refuses). The oracle here is the ruled fold set itself — the
    # words carry only printable ASCII and those sequences; FOLD_ROWS and the
    # per-word fold probes below pin the full fold, byte for byte.
    for i in range(-1, len(rows) + 1):
        raw = rows[i][2] if 0 <= i < len(rows) else b""
        want = fold_oracle(raw)
        p = subprocess.run([binp, "wordframe", str(i), "7", "8", "9"],
                           capture_output=True, timeout=30)
        got = p.stdout.decode().strip()
        if p.returncode != 0 or got != "1|%s|7|8|9" % want.hex():
            fails.append("FAIL wordframe %d -> %r, want %r" % (i, got, "1|%s|7|8|9" % want.hex()))
    painted = 0
    for name, text in ((r[0], r[2]) for r in rows):
        got, _, err = run_fold(binp, text)
        if err:
            fails.append("FAIL fold of word %s: %s" % (name, err))
        elif got is None or len(got) > 47 or any(c < 0x20 or c > 0x7E for c in got):
            fails.append("FAIL word %s does not fold into the paintable budget: %r" % (name, got))
        else:
            painted += 1
    ok = not fails
    lines = fails + ["fold: %d/%d rows, %d into rows, %d word probes, %d delegate probes, "
                     "%d/%d words paintable%s"
                     % (fold_ok, len(FOLD_ROWS), len(INTO_ROWS), len(probes), len(rows) + 2,
                        painted, len(rows), asan_note)]
    return ok, lines


# ---- the text-level round trip ---------------------------------------------------------

def read_all():
    files = {}
    for p in [H, C, "main/CMakeLists.txt", "main/display/orb_boot_overlay.c"] + list(CALLERS):
        with open(os.path.join(ROOT, p), "rb") as f:
            files[p] = f.read().decode("utf-8")
    with open(os.path.join(ROOT, WORDS), "rb") as f:
        return files, parse_words(f.read().decode("utf-8"))


ORB_BOOT_LIMIT = 47


def check(files, words):
    """(ok, lines): ids, table, keys and callers — no compiler needed."""
    fails = []
    ids, aliases = parse_enum(files[H])
    rows = parse_table(files[C])

    if len(set(ids)) != len(ids):
        fails.append("FAIL the enum names an id twice")
    if len(rows) != len(ids):
        fails.append("FAIL the enum ids %s but the table carries %d rows" % (len(ids), len(rows)))
    for i, (rid, _, _) in enumerate(rows):
        if i >= len(ids) or rid != ids[i]:
            fails.append("FAIL table row %d is [%s], which the enum does not put there" % (i, rid))

    # Aliases bracket exactly the upload family.
    want_alias = {"ORB_BOOT_UPLOAD_STAGE_FIRST": "ORB_BOOT_UPLOAD_COPYING",
                  "ORB_BOOT_UPLOAD_STAGE_LAST": "ORB_BOOT_UPLOAD_REMOVING"}
    for a, v in want_alias.items():
        if aliases.get(a) != v:
            fails.append("FAIL alias %s = %r, want %s" % (a, aliases.get(a), v))
    ups = [i for i, r in enumerate(rows) if r[1].startswith(b"upload.")]
    if aliases and all(a in aliases for a in want_alias):
        f_id = ids.index(want_alias["ORB_BOOT_UPLOAD_STAGE_FIRST"])
        l_id = ids.index(want_alias["ORB_BOOT_UPLOAD_STAGE_LAST"])
        if ups != list(range(f_id, l_id + 1)):
            fails.append("FAIL the upload.* rows are %s, not the FIRST..LAST range %d..%d"
                         % (ups, f_id, l_id))

    # Both directions against the word file: one id, one key, one sentence.
    seen = set()
    for _, slug, text in rows:
        seen.add(slug)
        key = "orb.boot." + slug.decode("utf-8")
        if key not in words:
            fails.append("FAIL table row %r names %s, which words.en.json does not have"
                         % (slug, key))
        elif words[key] != text:
            fails.append("FAIL %s says %r, the table carries %r" % (key, words[key], text))
    for key, text in words.items():
        slug = key[len("orb.boot."):].encode("utf-8")
        if slug not in seen:
            fails.append("FAIL orb.boot key %s has no table row (nobody reads it)" % key)
        elif not any(s == slug and t == text for _, s, t in rows):
            fails.append("FAIL orb.boot key %s says %r, no table row agrees" % (key, text))

    # No row may be so long that no fold could land it inside the stage budget; the
    # runtime rows prove the fold itself paints the rest of these claims.
    for _, slug, text in rows:
        if len(text) > 4 * ORB_BOOT_LIMIT:
            fails.append("FAIL table row %r is %d bytes of raw UTF-8, past any fold budget"
                         % (slug, len(text)))

    # A converted caller hands the glass a word, never a bare stage literal again;
    # only %.6s-composed lines (the theme-id line) may still call orb_boot_overlay
    # with a string the overlay will fold on its way down.
    for p in CALLERS:
        for no, line in enumerate(files[p].splitlines(), 1):
            if re.search(r"orb_boot_overlay\(\s*\"", line) and "%.6s" not in line:
                fails.append("FAIL %s:%d hands the overlay a stage literal: %s"
                             % (p, no, line.strip()[:70]))

    if '"display/orb_boot_words.c"' not in files["main/CMakeLists.txt"]:
        fails.append("FAIL main/CMakeLists.txt does not build display/orb_boot_words.c")
    # Fold placement: the word path owns it, and the overlay's TU stays
    # standalone-linkable for tools/host_boot_overlay_test.py, which links
    # orb_boot_overlay.c alone and pins band_text's direct-caller '?' rule.
    ov = files["main/display/orb_boot_overlay.c"]
    if re.search(r"orb_boot_word\(|orb_boot_fold_into\(|orb_boot_fold_impl", ov):
        fails.append("FAIL orb_boot_overlay.c references the fold or the table — the "
                     "overlay suite links that file alone and must keep working")
    if not re.search(r"void orb_boot_overlay_word\(", files[C]):
        fails.append("FAIL orb_boot_words.c no longer defines orb_boot_overlay_word()")
    if "orb_boot_fold_into(" not in files[C]:
        fails.append("FAIL orb_boot_overlay_word stopped folding its word before delegating")

    ok = not fails
    lines = fails + ["orb.boot: %d keys, %d table rows, round trip both directions"
                     % (len(words), len(rows))]
    return ok, lines


# ---- mutants: each planted drift must turn the check red ---------------------------------

def _sub(files, path, pat, rep):
    """Regex-substitute exactly once, or report the stale anchor."""
    new, n = re.subn(pat, rep, files[path], count=1)
    if n != 1:
        return None
    f2 = dict(files)
    f2[path] = new
    return f2


def _row_text_re(name):
    """Group 2 is the row's sentence literal, group 3 its tail."""
    return (r"(\[" + name + r"\]\s*=\s*\{\s*\"[^\"]*\"\s*,\s*)"
            r"\"(?:[^\"\\]|\\.)*\"(\s*\},)")


def _row_slug_re(name):
    """Group 2 is the row's slug literal."""
    return (r"(\[" + name + r"\]\s*=\s*\{\s*)"
            r"\"[^\"]*\"(\s*,\s*\"(?:[^\"\\]|\\.)*\"\s*\},)")


TEXT_MUTANTS = {
    "a-sentence-changed": lambda f: _sub(f, C, _row_text_re("ORB_BOOT_STORING"),
                                         "\\1\"storing!\"\\2"),
    "a-slug-renamed": lambda f: _sub(f, C, _row_slug_re("ORB_BOOT_STARTING"),
                                     "\\1\"started\"\\2"),
    "an-id-with-no-row": lambda f: _sub(f, H, r"(\n    ORB_BOOT_UPLOAD_COPYING,)",
                                        r"\n    ORB_BOOT_TROMBONE,\1"),
    "a-stage-literal-back": lambda f: _sub(f, "main/main.c",
                                           "(#include \"orb_boot_words.h\"\n)",
                                           "\\1    orb_boot_overlay(\"starting\", 0, 0, 0);\n"),
}

FOLD_MUTANT = (C, r"case 0x2026: return \"\.\.\.\";", 'case 0x2026: return ".";')


def main():
    files, words = read_all()
    with tempfile.TemporaryDirectory() as tmp:
        asan = True
        try:
            compile_driver(files[C], tmp, True)
        except subprocess.CalledProcessError:
            asan = False
        note = "" if asan else " (no ASan on this host: canary only)"
        try:
            binp = compile_driver(files[C], tmp, asan)
        except subprocess.CalledProcessError as e:
            print("FAIL the shipped orb_boot_words.c does not compile: %s"
                  % e.stderr.decode()[:800])
            print("host_boot_words_test: FAIL")
            return 1
        tok, tout = check(files, words)
        rok, rout = run_runtime(binp, parse_table(files[C]), note)
        ok, out = tok and rok, tout + rout
        if "--mutations" in sys.argv:
            if not ok:
                print("\n".join(out))
                sys.exit("the unmutated tree is red")
            rc = 0
            for name, mut in TEXT_MUTANTS.items():
                f2 = mut(files)
                if f2 is None:
                    print("MUT-FAIL stale anchor: %s" % name)
                    rc = 1
                    continue
                mok, mout = check(f2, words)
                red = [ln for ln in mout if ln.startswith("FAIL")]
                print("%s %s :: %s" % ("MUT-ESCAPED" if mok else "MUT-CAUGHT", name,
                                       "; ".join(red)[:160]))
                rc |= 1 if mok else 0
            for name, key, val in (("an-entry-lost", "orb.boot.ready", None),
                                   ("an-entry-added", "orb.boot.bogus", b"bogus")):
                w2 = dict(words)
                if val is None:
                    del w2[key]
                else:
                    w2[key] = val
                mok, mout = check(files, w2)
                red = [ln for ln in mout if ln.startswith("FAIL")]
                print("%s %s :: %s" % ("MUT-ESCAPED" if mok else "MUT-CAUGHT", name,
                                       "; ".join(red)[:160]))
                rc |= 1 if mok else 0
            path, pat, rep = FOLD_MUTANT
            mut_c = re.subn(pat, rep, files[path], count=1)
            if mut_c[1] != 1:
                print("MUT-FAIL stale anchor: the-fold-broken")
                rc = 1
            else:
                try:
                    fbinp = compile_driver(mut_c[0], tmp, asan)
                except subprocess.CalledProcessError:
                    fbinp = None
                if fbinp is None:
                    print("MUT-CAUGHT the-fold-broken :: the mutant would not even compile")
                else:
                    mok, mout = run_runtime(fbinp, parse_table(mut_c[0]), "")
                    red = [ln for ln in mout if ln.startswith("FAIL")]
                    print("%s the-fold-broken :: %s" % ("MUT-ESCAPED" if mok else "MUT-CAUGHT",
                                                        "; ".join(red)[:160]))
                    rc |= 1 if mok else 0
            return rc
        print("\n".join(out))
        print("host_boot_words_test: %s" % ("PASS" if ok else "FAIL"))
        return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

