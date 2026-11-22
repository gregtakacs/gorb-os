#!/usr/bin/env python3
"""Host bench for one photo app's folders on the card (main/gallery/orb_photo_tree.c, §71 ruling 2).

The shipped builder, compiled with host gcc exactly as the firmware builds it, beside the shipped
orb_page_rules.c (whose orb_page_slug_ok it judges the slug with — one rule, not two) and beside
orb_photo_fmt.c so the album walk's kind rule can be driven from its own shipped text, lifted out
of orb_photo.c by lift_walk() below and never copied here. The checks:

- the three parts of a tree answer as /sd/images/<slug>, /.cache and /.up on the end of it, and a
  23-byte slug — the longest one — still answers inside the 64 bytes the engine copies into;
- a refusal is a refusal: an empty slug, a NULL one, a 24-byte one, and every slug that is not the
  manifest's [a-z0-9_]{1,23} — a dot-dot, a slash, a backslash, a space, a percent, high bytes, a
  trailing newline; a part the tree does not have; and a cap too small for the answer, whole;
- a python model of the rule, run over random byte strings: the builder accepts exactly when the
  model does, answers the model's bytes, and never lets a slug segment hold "..", "//", a backslash
  or a byte outside the alphabet — which is the security property, held against every input;
- orb_photo_tree_engine_dir names the engine's two own folders and nothing else, and the walk's
  kind rule passes them in the same silence as "." and ".." (§71 ruling 2);
- the lints that keep the two halves honest: the base is the SD mount's, the two caps are the page
  rules' and the file store's, the .c stays free of IDF headers, and the file is in the build.

Run:  python3 tools/host_photo_tree_test.py              (rc 0 = pass)
      python3 tools/host_photo_tree_test.py --mutations  (proves the checks bite)
"""
import os
import random
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
GAL, PAGE, APP, SD = (os.path.join(ROOT, "main", d) for d in ("gallery", "page", "app", "sd"))
ART = os.path.join(ROOT, "main", "art")            # orb_disc.h, which the fmt half includes
TREE_C, TREE_H = os.path.join(GAL, "orb_photo_tree.c"), os.path.join(GAL, "orb_photo_tree.h")
PHOTO_C, FMT_C = os.path.join(GAL, "orb_photo.c"), os.path.join(GAL, "orb_photo_fmt.c")
RULES_C, RULES_H = os.path.join(PAGE, "orb_page_rules.c"), os.path.join(PAGE, "orb_page_rules.h")
JSON_C = os.path.join(APP, "orb_json.c")
SD_H, FILES_H = os.path.join(SD, "orb_sd.h"), os.path.join(SD, "orb_files.h")
CMAKE = os.path.join(ROOT, "main", "CMakeLists.txt")
for _p in (TREE_C, TREE_H, PHOTO_C, FMT_C, RULES_C, RULES_H, JSON_C, SD_H, FILES_H, CMAKE):
    if not os.path.exists(_p):
        sys.exit("missing " + _p + " — the checks below have no fallback")

INC = [GAL, ART, PAGE, APP, SD]
ALPHA = b"abz09_-./\\%A \x00\xff"            # the model's alphabet: one slug byte, and everything else
SUFFIX = {0: "", 1: "/.cache", 2: "/.up"}   # §71 ruling 2's three parts, as the model reads them


def define_str(path, name):
    """A `#define NAME "value"` line's value, read out of the shipped header."""
    m = re.search(r'#define\s+' + name + r'\s+"([^"]*)"', open(path, encoding="utf-8").read())
    if not m:
        raise SystemExit("%s names no %s: the lint has nothing to compare" % (path, name))
    return m.group(1)


def define_int(path, name):
    """A `#define NAME 64` or `#define NAME 24u` line's number, same."""
    m = re.search(r'#define\s+' + name + r'\s+(\d+)u?\b', open(path, encoding="utf-8").read())
    if not m:
        raise SystemExit("%s names no %s: the lint has nothing to compare" % (path, name))
    return int(m.group(1))


def lift_walk(text):
    """orb_fx_walk_dir_kind and the three kinds it answers with, verbatim out of the shipped
    orb_photo.c — the one function the engine's descent calls, so this bench cannot drift from it
    and the walk's own file stays the single place its rule is written."""
    m = re.search(r"#define ORB_GAL_DIR_ALBUM[\s\S]*?^int orb_fx_walk_dir_kind"
                  r"\(const char \*name\)\n\{[\s\S]*?\n\}", text, re.M)
    if not m:
        raise SystemExit("orb_photo.c no longer carries orb_fx_walk_dir_kind in the shape this "
                         "bench lifts: the walk's kind rule moved and these checks have no target")
    return m.group(0)


DRIVER = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "orb_photo_tree.h"

extern int orb_fx_walk_dir_kind(const char *name);          /* lifted, see lift_walk() */

#define POOL 64                                            /* the longest slug this bench feeds */
#define BUF 512
static char pool[POOL];
static char buf[BUF];

static int hx(int c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

/* One argument's hex into pool, NUL-terminated: an embedded \000 in the argument is then the byte
 * the C string stops at, exactly as it is on the card. "-" is the NULL pointer. */
static char *decode(const char *s, int *bad)
{
    *bad = 0;
    if (strcmp(s, "-") == 0) return NULL;
    const size_t l = strlen(s);
    if ((l % 2) || l / 2 >= POOL) { *bad = 1; return pool; }
    for (size_t i = 0; i < l; i += 2) {
        const int hi = hx(s[i]), lo = hx(s[i + 1]);
        if (hi < 0 || lo < 0) { *bad = 1; return pool; }
        pool[i / 2] = (char) (hi * 16 + lo);
    }
    pool[l / 2] = '\0';
    return pool;
}

static char *tok(char **p)
{
    char *s = *p;
    if (s == NULL) return NULL;
    char *sp = strchr(s, ' ');
    if (sp == NULL) { *p = NULL; return s; }
    *sp = '\0';
    *p = sp + 1;
    return s;
}

static size_t nlen(const char *s, size_t cap)
{
    size_t n = 0;
    while (n < cap && s[n] != '\0') n++;
    return n;
}

static int dirty(void)                                 /* did the call write a single byte? */
{
    const unsigned char *u = (const unsigned char *) buf;
    for (size_t i = 0; i < BUF; i++)
        if (u[i] != 0xAAu) return 1;
    return 0;
}

static void phex(const char *s, size_t n)
{
    for (size_t i = 0; i < n; i++) printf("%02x", (unsigned char) s[i]);
}

int main(void)
{
    char line[1024];
    while (fgets(line, sizeof line, stdin)) {
        line[strcspn(line, "\r\n")] = '\0';
        char *rest = strchr(line, ' ');
        if (rest == NULL) continue;
        *rest++ = '\0';
        int bad = 0;
        if (!strcmp(line, "dir")) {                       /* hex part cap nullout */
            char *h = tok(&rest), *pb = tok(&rest), *cb = tok(&rest), *nb = tok(&rest);
            if (h == NULL || pb == NULL || cb == NULL || nb == NULL) return 2;
            char *slug = decode(h, &bad);
            if (bad) return 2;
            const int cap = atoi(cb), null_out = atoi(nb);
            memset(buf, 0xAA, sizeof buf);
            const int rc = orb_photo_tree_dir(null_out ? NULL : buf, (size_t) cap, slug,
                                              (orb_photo_tree_part_t) atoi(pb));
            const size_t len = nlen(buf, sizeof buf);
            printf("DIR rc=%d n0=%d dirty=%d len=%d hex=", rc,
                   (!null_out && cap > 0 && buf[0] == '\0') ? 1 : 0, dirty(), (int) len);
            phex(buf, len < 80 ? len : 80);
            printf("\n");
        } else if (!strcmp(line, "edir") || !strcmp(line, "dirkind")) {   /* hex */
            char *h = tok(&rest);
            if (h == NULL) return 2;
            char *nm = decode(h, &bad);
            if (bad) return 2;
            if (!strcmp(line, "edir")) printf("EDIR %d\n", orb_photo_tree_engine_dir(nm));
            else printf("DIRKIND %d\n", orb_fx_walk_dir_kind(nm));
        }
    }
    return 0;
}
"""


def build(d, mut=None):
    """The shipped bytes — with one mutant applied to one of them, if asked — into the bench's
    driver: the lifted walk, the builder, the slug rule it judges with, and the fmt half behind
    both. The mutated copies sit first on the include path, so the .c and the walk see one tree."""
    text = {}
    for key, path in (("tree", TREE_C), ("treeh", TREE_H), ("photo", PHOTO_C)):
        with open(path, encoding="utf-8") as f:
            text[key] = f.read()
    if mut is not None:
        key, a, b = mut
        if a not in text[key]:
            raise SystemExit("mutation %r does not apply to %s -- rewrite the bench" % (a[:60], key))
        text[key] = text[key].replace(a, b, 1)
    lift = ('#include <string.h>\n#include "orb_photo_fmt.h"\n#include "orb_photo_tree.h"\n\n'
            + lift_walk(text["photo"]) + "\n")
    for name, body in (("orb_photo_tree.h", text["treeh"]), ("orb_photo_tree.c", text["tree"]),
                       ("lift.c", lift), ("drv.c", DRIVER)):
        with open(os.path.join(d, name), "w") as f:
            f.write(body)
    exe = os.path.join(d, "h")
    args = ["gcc", "-std=c11", "-O1", "-Wall", "-Wextra", "-Werror", "-D_GNU_SOURCE", "-I", d]
    args += sum([["-I", i] for i in INC], [])
    args += ["-o", exe, os.path.join(d, "drv.c"), os.path.join(d, "lift.c"),
             os.path.join(d, "orb_photo_tree.c"), RULES_C, FMT_C, JSON_C, "-lm"]
    r = subprocess.run(args, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit("compile failed:\n" + r.stderr)
    return exe


def ask(exe, lines):
    """Every line at once, in one run of the bench: the model's table is a batch, not a fork."""
    out = subprocess.run([exe], input="".join(l + "\n" for l in lines),
                         capture_output=True, text=True).stdout
    return out.splitlines()


def parse(line):
    """One DIR witness into (rc, out[0] is NUL, any byte written, answer length, answer bytes)."""
    f = dict(kv.split("=", 1) for kv in line.split(" ")[1:])
    return (int(f["rc"]), int(f["n0"]), int(f["dirty"]), int(f["len"]), bytes.fromhex(f["hex"]))


def slug_ok(b):
    """The app manifest's rule (§3.2) as the model reads it: 1-23 bytes of a-z 0-9 _."""
    return 1 <= len(b) <= 23 and all((0x61 <= c <= 0x7A) or (0x30 <= c <= 0x39) or c == 0x5F
                                     for c in b)


def model(raw, part):
    """The answer §71 ruling 2 wants for the bytes handed in. A C string ends at its first NUL, so
    the slug the rule judges is whatever comes before one."""
    if raw is None:
        return None
    eff = raw.split(b"\x00", 1)[0]
    if not slug_ok(eff) or part not in SUFFIX:
        return None
    return b"/sd/images/" + eff + SUFFIX[part].encode()


def want(raw, part, cap, nul):
    """The request line for one call: the slug as hex, "-" for the NULL pointer."""
    return "dir %s %d %d %d" % ("-" if raw is None else raw.hex(), part, cap, nul)


def edline(raw):
    return "edir " + ("-" if raw is None else raw.hex())


def kdline(raw):
    return "dirkind " + ("-" if raw is None else raw.hex())


def checks(exe, quiet=False):
    """Every answer the builder and the walk's kind rule give, against §71's words."""
    fails = 0

    def ck(c, what):
        nonlocal fails
        if not quiet:
            print(("ok    " if c else "FAIL  ") + what)
        fails += not c

    def run(cases):
        """One batch of builder calls, in order; a short answer pads, so the checks stay indexable."""
        rows = [parse(l) for l in ask(exe, [want(*cs) for cs in cases])]
        ck(len(rows) == len(cases), "the bench answered each of its %d calls" % len(cases))
        return rows + [(0, 0, 0, 0, b"")] * (len(cases) - len(rows))

    # ---- the three parts, and the longest slug the rule allows ------------------------------
    tree = run([(b"clock", p, 64, 0) for p in (0, 1, 2)])
    ck([r[4] for r in tree] == [b"/sd/images/clock", b"/sd/images/clock/.cache",
                                b"/sd/images/clock/.up"] and all(r[0] == 1 for r in tree),
       "one app's tree is its originals, its cache and its staging: %s"
       % [r[4].decode("latin-1") for r in tree])
    full = (b"abz09_" * 4)[:23]                        # 23 bytes of the slug alphabet: the cap's edge
    big = run([(full, p, 64, 0) for p in (0, 1, 2)])
    lens = [r[3] for r in big]
    ck(all(r[0] == 1 for r in big) and lens == [34, 41, 38] and max(lens) < 64,
       "a 23-byte slug answers for all three parts, the longest in %d of the 64 the engine copies: %s"
       % (max(lens), lens))
    ck([r[4] for r in big] == [b"/sd/images/" + full + s for s in (b"", b"/.cache", b"/.up")],
       "the same three endings on a full-length slug, with no trailing slash on any of them")

    # ---- what the builder refuses, and how it leaves out ---------------------------------------
    refused = [b"", b"../x", b"..", b".", b"a/b", b"a\\b", b"Gallery", b"a-b", b"a b", b"a%2e",
               b"a\xffb", b"a\n", b"a" * 24, b"\x00", b"/sd/images/x", b"..\\", b"a\x7f"]
    rows = run([(s, 0, 64, 0) for s in refused])
    bad = [(refused[i], rows[i][:2]) for i, r in enumerate(rows) if r[0] != 0 or r[1] != 1]
    ck(not bad, "every slug that is not the manifest's is refused with out emptied: %s" % (bad[:4],))
    nulls = run([(None, p, 64, 0) for p in (0, 1, 2)])
    ck(all(r[0] == 0 and r[1] == 1 for r in nulls),
       "no slug at all — a NULL one — is refused for every part, with out emptied")
    nul = run([(b"a\x00b", 1, 64, 0)])
    ck(nul[0][0] == 1 and nul[0][4] == b"/sd/images/a/.cache",
       "a slug whose bytes go past a NUL is the slug up to it: %s" % nul[0][4])
    parts = run([(b"clock", -1, 64, 0), (b"clock", 3, 64, 0), (b"clock", 99, 64, 0)])
    ck(all(r[0] == 0 and r[1] == 1 for r in parts),
       "a part the tree does not have is refused, as cast in and in out: -1, 3 and 99")
    caps = run([(b"clock", 1, 0, 0), (b"clock", 1, 23, 0), (b"clock", 1, 24, 0), (b"clock", 0, 64, 1)])
    ck(caps[0][0] == 0 and caps[0][2] == 0, "a cap of 0 is refused without writing a single byte")
    ck(caps[1][0] == 0 and caps[1][1] == 1,
       "a cap one byte short of the answer is refused whole, out emptied, not written up to it")
    ck(caps[2][0] == 1 and caps[2][4] == b"/sd/images/clock/.cache",
       "a cap of the answer plus its NUL is accepted, and the answer is whole")
    ck(caps[3][0] == 0, "a NULL out is refused rather than written through")

    # ---- the two folders of the engine's own, and the walk that passes them ------------------
    yes, no = [b".cache", b".up"], [b".Cache", b".cache ", b".up/", b"cache", b".", b"..",
                                    b".cache2", b".upload", b"", None]
    got = [int(a.split(" ")[1]) for a in ask(exe, [edline(s) for s in yes + no])]
    ck(got[:2] == [1, 1] and len(got) == 12 and not any(got[2:]),
       "the engine's own folders are \".cache\" and \".up\" byte for byte, and nothing else: %s" % (got,))
    table = [(b".cache", 2), (b".up", 2), (b".", 2), (b"..", 2), (b".hidden", 3), (b"Summer", 1),
             (b"Beach", 1), (b"._Beach", 3), (None, 3)]
    kinds = [int(a.split(" ")[1]) for a in ask(exe, [kdline(s) for s, _ in table])]
    ck(kinds == [w for _, w in table],
       "the shipped walk passes the tree's two folders in the same silence as \".\" and \"..\", "
       "and still calls a hidden one bad: %s (want %s)" % (kinds, [w for _, w in table]))

    # ---- the rule against a model, over every byte string this bench can make ----------------
    rnd = random.Random(20261122)
    junk = [bytes(rnd.choice(ALPHA) for _ in range(rnd.randint(0, 30))) for _ in range(3000)]
    good = [bytes(rnd.choice(b"abz09_") for _ in range(rnd.randint(1, 23))) for _ in range(1000)]
    cases = [(raw, i % 3, 64, 0) for i, raw in enumerate(junk + good)]
    rows = run(cases)
    wrong, acc = [], []
    for (raw, p, _cap, _n), r in zip(cases, rows):
        exp = model(raw, p)
        if exp is None and (r[0] != 0 or r[1] != 1):
            wrong.append((raw, p, r[:2]))
        elif exp is not None and (r[0] != 1 or r[4] != exp or r[3] != len(exp)):
            wrong.append((raw, p, r))
        elif exp is not None:
            acc.append(r[4])
    ck(not wrong, "%d byte strings over the hostile alphabet and %d real slugs, three parts each: "
                  "the builder accepts exactly when the slug rule does and answers the model's "
                  "bytes (%s)" % (len(junk), len(good), wrong[:3]))
    ck(acc and all(inside(a) for a in acc) and len(acc) > 100,
       "%d of them accepted, and not one answer leaves /sd/images/<slug> whole" % len(acc))
    for c, what in lints():
        ck(c, what)
    return fails


def lints():
    """The promises between the files that no compile can see: one base, one slug cap, one dir
    cap, no IDF in the pure half, the walk asking the tree instead of naming it, the build that
    carries the lot."""
    out = []
    base = define_str(SD_H, "ORB_SD_BASE")
    out.append((define_str(TREE_H, "ORB_PHOTO_TREE_BASE") == base + "/images",
                "the tree hangs off the card's own mount: %s plus \"/images\"" % base))
    slug = define_int(RULES_H, "ORB_PAGE_SLUG_MAX")
    out.append((define_int(TREE_H, "ORB_PHOTO_SLUG_MAX") == slug,
                "one slug cap, the app manifest's: ORB_PAGE_SLUG_MAX is %d" % slug))
    dmax = define_int(FILES_H, "ORB_FILES_DIR_MAX")
    out.append((define_int(TREE_H, "ORB_PHOTO_TREE_DIR_MAX") == dmax,
                "one dir cap, the file store's, so every answer fits what orb_file_src_t copies: %d"
                % dmax))
    src = open(TREE_C, encoding="utf-8").read()
    out.append((re.search(r'#\s*include\s*[<"]\s*(?:esp_|esp32|freertos/|lvgl)', src, re.I) is None,
                "the builder stays pure: no IDF, LVGL or FreeRTOS include reaches into it"))
    out.append(("orb_page_slug_ok(slug)" in src,
                "the builder judges the slug with the page rules' own rule, not a copy of it"))
    out.append((re.search(r"\[a-z0-9_\]", src) is None and "c >= 'a'" not in src,
                "and invents no second slug alphabet to judge with"))
    out.append(("\"gallery/orb_photo_tree.c\"" in open(CMAKE, encoding="utf-8").read(),
                "main/CMakeLists.txt builds the file: the firmware carries the builder"))
    out.append(("if (orb_photo_tree_engine_dir(name)) return ORB_GAL_DIR_SKIP;"
                in open(PHOTO_C, encoding="utf-8").read(),
                "the walk asks the tree and answers SKIP in one line: the two names live once"))
    return out


MUTATIONS = [
    # the builder's refusals, one at a time: each is a clause a hostile slug would ride out of
    # /sd/images/<slug>, or a hole the engine's own caller could fall into.
    ("tree", r"|| !orb_page_slug_ok(slug))", ")"),
    ("tree", "!orb_page_slug_ok(slug)", "strlen(slug) >= ORB_PHOTO_SLUG_MAX"),
    ("tree", r"if ((unsigned int) part > (unsigned int) ORB_PHOTO_TREE_STAGING)",
     r"if ((unsigned int) part > (unsigned int) ORB_PHOTO_TREE_STAGING + 1u)"),
    ("tree", "if (n < 0 || (size_t) n >= cap) {", "if (n < 0) {"),
    ("tree", "(size_t) n >= cap", "(size_t) n > cap"),
    ("tree", r"if (out != NULL && cap > 0) out[0] = '\0';", r"if (0) out[0] = '\0';"),
    # the two names, and the join they are hung on
    ("treeh", '#define ORB_PHOTO_TREE_CACHE  ".cache"', '#define ORB_PHOTO_TREE_CACHE  ".cach"'),
    ("treeh", '#define ORB_PHOTO_TREE_UP     ".up"', '#define ORB_PHOTO_TREE_UP     ".u"'),
    ("tree", r"return strcmp(name, ORB_PHOTO_TREE_CACHE) == 0 || strcmp(name, ORB_PHOTO_TREE_UP) == 0;",
     r"return strncmp(name, ORB_PHOTO_TREE_CACHE, 6) == 0 || strncmp(name, ORB_PHOTO_TREE_UP, 3) == 0;"),
    ("tree", 'if (part == ORB_PHOTO_TREE_CACHED) tail = "/" ORB_PHOTO_TREE_CACHE;',
     'if (part == ORB_PHOTO_TREE_CACHED) tail = "/" ORB_PHOTO_TREE_UP;'),
    ("tree", r'ORB_PHOTO_TREE_BASE "/%s%s", slug, tail);', r'ORB_PHOTO_TREE_BASE "%s%s", slug, tail);'),
    # and the walk's one line, which is the whole of §71 ruling 2's silence
    ("photo", "    if (orb_photo_tree_engine_dir(name)) return ORB_GAL_DIR_SKIP;\n", ""),
]


def main():
    mode_mut = "--mutations" in sys.argv[1:]
    with tempfile.TemporaryDirectory(prefix="hosttree") as d:
        if mode_mut:
            caught = 0
            for key, a, b in MUTATIONS:
                exe = build(d, (key, a, b))
                bit = checks(exe, quiet=True) > 0
                print(("bites " if bit else "MISSED") + "  " + a[:70])
                caught += bit
            print("%d of %d mutants caught" % (caught, len(MUTATIONS)))
            return 0 if caught == len(MUTATIONS) else 1
        fails = checks(build(d))
        print("RESULT: pass" if not fails else "RESULT: %d failed" % fails)
        return 1 if fails else 0


def inside(a):
    """§71 ruling 3 as a predicate: the answer is the base, a slug, and at most the engine's own
    ending on it — no traversal, no empty segment, no backslash, and short enough to copy."""
    if not a.startswith(b"/sd/images/") or len(a) >= 64:
        return False
    rest = a[11:]
    for suf in (b"/.cache", b"/.up", b""):
        if rest.endswith(suf):
            seg = rest[:len(rest) - len(suf)] if suf else rest
            return slug_ok(seg) and b".." not in a and b"//" not in a and b"\\" not in a
    return False


if __name__ == "__main__":
    sys.exit(main())
