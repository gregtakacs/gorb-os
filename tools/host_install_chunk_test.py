#!/usr/bin/env python3
"""tools/host_install_chunk_test.py — an app install gives its internal read buffer back
(bench F8 item 3's one provable leak).

What was wrong: orb_app_install.c reads the card and the apps partition through one
stream buffer, s_chunk, reserved by ensure_chunk() from INTERNAL RAM (up to 4 KB on a
4 KB / 2 KB / 1 KB ladder) the first time a LAN install, a menu install or the memory
front needs it — and only the boot resolver ever freed it. On a board whose steady state
measured 6-8 KB internal free with a 3.3-3.8 KB largest block (Bronze, 2026-11-19), the
first install of a boot kept half of that from lwIP and the K2 gate until the next
reboot. Now chunk_release() runs in install_close() — the end of every card install
(install_from_stem's ladder always ends there, success or refusal), before the card lock
is given back — and at the end of orb_app_install_image().

This LIFTS from main/app/orb_app_install.c verbatim: the buffer's statics and ladder
bounds, ensure_chunk(), chunk_release(), install_close() and orb_app_install_image(); it
compiles them on host gcc under ASan/UBSan beside counted heap_caps_malloc/free (by
capability), a card lock that records whether it was held at each free, and an
install_ladder() shim that calls the REAL ensure_chunk() and writes the buffer before it
succeeds or refuses as scripted. The card front is played exactly as install_from_stem
does it (open takes the lock, the ladder, install_close), and a lint pins that shape in
the shipping install_from_stem — lifting that function itself would tie this file to the
F7 answer work landing in it beside this one.

  1 success-frees          a card install that reads and succeeds: 0 live internal blocks
  2 refusal-frees          a card install that reads, then refuses: 0 live
  3 early-refusal          a refusal before any read: 0 live, nothing freed twice
  4 second-install         a second install reserves the buffer again and frees it again
  5 one-kb-rung            4 KB and 2 KB refused: the 1 KB rung serves, then is freed,
                           s_chunk_bytes back to 0
  6 freed-under-lock       every free of the buffer happens with the card lock held
  7 memory-front           orb_app_install_image, success and refusal: 0 live
  L lint                   install_from_stem ends its ladder with install_close(src.fd);
                           install_job and orb_app_install go through install_from_stem;
                           the boot resolver releases through chunk_release()

--mutations: the release taken out of install_close (1), out of orb_app_install_image
(7), and chunk_release no longer clearing the pointer (4: ASan's use-after-free).
--root DIR: the pre-fix tree (i6-merge) fails case 1.

Run:  python3 tools/host_install_chunk_test.py [--mutations] [--root DIR]
"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
NL = "\n"


def brace_fn(text, sig):
    i = text.index(sig)
    j = text.index("{", i)
    depth, k = 0, j
    while True:
        if text[k] == "{":
            depth += 1
        elif text[k] == "}":
            depth -= 1
            if depth == 0:
                return text[i:k + 1]
        k += 1


def lift(src):
    """The pieces, verbatim, in the order a host TU needs them: (before the ladder shim,
    after it), plus the names a pre-fix tree lacks."""
    pre, post, missing = [], [], []
    m = re.search(r"^static uint8_t \*s_chunk;\n.*?^static uint32_t  s_chunk_bytes;.*?$", src, re.S | re.M)
    if not m:
        raise SystemExit("lift: s_chunk's statics moved")
    pre.append(m.group(0) + NL)
    pre.append(brace_fn(src, "static esp_err_t ensure_chunk(void)") + NL)
    if "static void chunk_release(void)" in src:
        pre.append(brace_fn(src, "static void chunk_release(void)") + NL)
    else:
        missing.append("chunk_release")
    m = re.search(r"^typedef struct \{\n    int              fd;.*?\} appsrc_t;", src, re.S | re.M)
    if not m:
        raise SystemExit("lift: appsrc_t moved")
    pre.append(m.group(0) + NL)
    post.append(brace_fn(src, "static void install_close(int fd)") + NL)
    post.append(brace_fn(src, "esp_err_t orb_app_install_image(") + NL)
    return "".join(pre), "".join(post), missing


def lint(src):
    problems = []
    body = brace_fn(src, "static esp_err_t install_from_stem(")
    # F13: the ladder may park and reopen the card for the knob ask, so the close takes the
    # source's fd (whatever the ladder left open), not the one open_verified_stem returned.
    a, b = body.find("install_ladder("), body.find("install_close(src.fd);")
    if a < 0 or b < a:
        problems.append("install_from_stem no longer ends its ladder with install_close(src.fd)")
    o = body.find("open_verified_stem(")
    if o < 0 or o > a or "if (fd < 0)" not in body[o:a]:
        problems.append("install_from_stem's only path into the ladder is no longer an open fd")
    if "install_from_stem(" not in brace_fn(src, "static void install_job(void *arg)"):
        problems.append("install_job no longer goes through install_from_stem")
    if "install_from_stem(" not in brace_fn(src, "esp_err_t orb_app_install(const char *stem"):
        problems.append("orb_app_install no longer goes through install_from_stem")
    if "chunk_release();" not in brace_fn(src, "int orb_app_install_resolve_boot(void)"):
        problems.append("the boot resolver does not release through chunk_release()")
    allocs = re.findall(r"\bs_chunk\s*=\s*heap_caps_malloc", src)
    if len(allocs) != 1 or not re.search(r"\bs_chunk\s*=\s*heap_caps_malloc",
                                         brace_fn(src, "static esp_err_t ensure_chunk(void)")):
        problems.append("s_chunk is allocated somewhere other than ensure_chunk()")
    return problems


PRE = r"""
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_FAIL -1
#define ESP_ERR_NO_MEM 0x101
#define ESP_ERR_NOT_FOUND 0x105
#define MALLOC_CAP_8BIT     0x4u
#define MALLOC_CAP_INTERNAL 0x800u
#define ORBAPP_HDR_WORDS 16
typedef struct { int dummy; } esp_partition_t;
typedef struct { char slug[16]; } orbapp_hdr_t;

/* counted heap: the live internal blocks are the finding */
static int  g_live_internal, g_frees_unlocked, g_fail_over;   /* asks larger than g_fail_over fail */
static bool g_lock;
static int  g_lock_takes, g_lock_gives;
static void *heap_caps_malloc(size_t n, uint32_t caps)
{
    if (g_fail_over && n > (size_t)g_fail_over) return NULL;
    size_t *p = malloc(n + sizeof(size_t) * 2);
    if (!p) return NULL;
    p[0] = caps; p[1] = n;
    if (caps & MALLOC_CAP_INTERNAL) g_live_internal++;
    return p + 2;
}
static void heap_caps_free(void *v)
{
    if (!v) return;
    size_t *p = (size_t *)v - 2;
    if (p[0] & MALLOC_CAP_INTERNAL) g_live_internal--;
    if (!g_lock) g_frees_unlocked++;
    free(p);
}
static void orb_sd_lock(void) { g_lock = true; g_lock_takes++; }
static void orb_sd_unlock(void) { g_lock = false; g_lock_gives++; }
static int close(int fd) { (void)fd; return 0; }
"""

MID = r"""
static const esp_partition_t g_part;
static const esp_partition_t *apps_partition(void) { return &g_part; }
static esp_err_t install_failed(esp_err_t e, const char *w, char *why, size_t whysz)
{
    if (why && whysz) snprintf(why, whysz, "%s", w ? w : "");
    return e;
}
static const char *read_and_check_header(const appsrc_t *s, orbapp_hdr_t *h, const char *stem, uint32_t *raw)
{
    (void)s; (void)stem; memset(h, 0, sizeof *h); memset(raw, 0, ORBAPP_HDR_WORDS * 4);
    return NULL;
}
/* The ladder: the real ensure_chunk(), the buffer written end to end, then the script. */
static int g_script;   /* 0 read+ok, 1 read+refuse, 2 refuse before reading */
static esp_err_t install_ladder(const esp_partition_t *p, const appsrc_t *src, const orbapp_hdr_t *h,
                                const uint32_t *raw, const char *stem, bool lan, char *why, size_t whysz)
{
    (void)p; (void)src; (void)h; (void)raw; (void)stem; (void)lan;
    if (g_script == 2) return install_failed(ESP_FAIL, "refused before a read", why, whysz);
    if (ensure_chunk() != ESP_OK) return install_failed(ESP_ERR_NO_MEM, "out of memory", why, whysz);
    memset(s_chunk, 0x5a, s_chunk_bytes);
    if (g_script == 1) return install_failed(ESP_FAIL, "the payload CRC did not match", why, whysz);
    return ESP_OK;
}
"""

POST = r"""
static int fails;
static void check(const char *name, bool ok, const char *d)
{
    printf("%s %s%s%s\n", ok ? "PASS" : "FAIL", name, ok ? "" : " :: ", ok ? "" : d);
    if (!ok) fails++;
}
/* install_from_stem's card front: open takes the lock, the ladder, install_close. */
static esp_err_t card_install(int script)
{
    char why[96];
    g_script = script;
    orb_sd_lock();
    const appsrc_t src = { .fd = 7, .locked = true };
    orbapp_hdr_t h; uint32_t raw[ORBAPP_HDR_WORDS];
    const esp_err_t ret = install_ladder(&g_part, &src, &h, raw, "clock", true, why, sizeof why);
    install_close(7);
    return ret;
}
int main(void)
{
    char d[128];
    esp_err_t e;

    e = card_install(0);
    snprintf(d, sizeof d, "ret=%d live_internal=%d", e, g_live_internal);
    check("1 success-frees", e == ESP_OK && g_live_internal == 0, d);

    e = card_install(1);
    snprintf(d, sizeof d, "ret=%d live_internal=%d", e, g_live_internal);
    check("2 refusal-frees", e != ESP_OK && g_live_internal == 0, d);

    e = card_install(2);
    snprintf(d, sizeof d, "ret=%d live_internal=%d", e, g_live_internal);
    check("3 early-refusal", e != ESP_OK && g_live_internal == 0, d);

    e = card_install(0);
    esp_err_t e2 = card_install(0);
    snprintf(d, sizeof d, "ret=%d,%d live_internal=%d", e, e2, g_live_internal);
    check("4 second-install", e == ESP_OK && e2 == ESP_OK && g_live_internal == 0, d);

    g_fail_over = 1024;
    g_script = 0;
    orb_sd_lock();
    const esp_err_t er = ensure_chunk();
    const uint32_t rung = s_chunk_bytes;
    install_close(7);
    g_fail_over = 0;
    snprintf(d, sizeof d, "ret=%d rung=%u after=%u live_internal=%d", er, (unsigned)rung,
             (unsigned)s_chunk_bytes, g_live_internal);
    check("5 one-kb-rung", er == ESP_OK && rung == 1024 && s_chunk_bytes == 0 && g_live_internal == 0, d);

    snprintf(d, sizeof d, "frees_unlocked=%d takes=%d gives=%d", g_frees_unlocked, g_lock_takes, g_lock_gives);
    check("6 freed-under-lock", g_frees_unlocked == 0 && g_lock_takes == g_lock_gives, d);

    static const uint8_t img[64];
    char why[96];
    g_script = 0;
    e = orb_app_install_image(img, sizeof img, why, sizeof why);
    g_script = 1;
    e2 = orb_app_install_image(img, sizeof img, why, sizeof why);
    snprintf(d, sizeof d, "ret=%d,%d live_internal=%d", e, e2, g_live_internal);
    check("7 memory-front", e == ESP_OK && e2 != ESP_OK && g_live_internal == 0, d);

    printf("DONE fails=%d\n", fails);
    return fails ? 1 : 0;
}
"""

MUTANTS = {
    "close-keeps-buffer": ("    chunk_release();            /* F8: the read buffer is the install's, not the boot's */\n",
                           "", "FAIL 1 "),
    "image-keeps-buffer": ("    chunk_release();            /* F8: as install_close() does for the card front */\n",
                           "", "FAIL 7 "),
    "release-keeps-pointer": ("    s_chunk = NULL;\n    s_chunk_bytes = 0;", "    s_chunk_bytes = 0;", "Sanitizer"),
}


def build_run(work, text, tag):
    c = os.path.join(work, re.sub(r"\W", "_", tag) + ".c")
    exe = c[:-2]
    open(c, "w", encoding="utf-8").write(text)
    r = subprocess.run(["gcc", "-std=gnu11", "-O1", "-g", "-fsanitize=address,undefined",
                        "-fno-sanitize-recover=all", "-Wall", "-Wextra", "-Werror",
                        "-Wno-unused-function", "-Wno-unused-variable", "-o", exe, c],
                       capture_output=True, text=True, timeout=120)
    if r.returncode:
        return 99, "BUILD FAILED (%s)%s%s" % (tag, NL, r.stderr[-3000:])
    r = subprocess.run([exe], capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout + r.stderr[-6000:]


def main(argv):
    root, do_mut = os.path.dirname(HERE), False
    rest = list(argv)
    while rest:
        a = rest.pop(0)
        if a == "--root":
            root = os.path.abspath(rest.pop(0))
        elif a == "--mutations":
            do_mut = True
        else:
            raise SystemExit("unknown argument: " + a)
    src = open(os.path.join(root, "main", "app", "orb_app_install.c"), encoding="utf-8").read()
    pre, post, missing = lift(src)
    if missing:
        print("lift-missing: " + ", ".join(missing) + " (a pre-fix tree)")
    failed = []
    with tempfile.TemporaryDirectory(prefix="ichunk-") as work:
        print("== battery ==")
        full = PRE + pre + MID + post + POST
        rc, out = build_run(work, full, "battery")
        sys.stdout.write(out)
        if rc or "DONE fails=0" not in out:
            failed.append("battery")
        problems = lint(src)
        for p in problems:
            print("FAIL L lint :: " + p)
        if problems:
            failed.append("lint")
        else:
            print("PASS L lint")
        if do_mut:
            for name, (old, new, red) in MUTANTS.items():
                if full.count(old) != 1:
                    print("mutant %-22s anchor found %d times" % (name, full.count(old)))
                    failed.append("mutant:" + name)
                    continue
                rc, out = build_run(work, full.replace(old, new), name)
                caught = rc not in (0, 99) and red in out
                print("mutant %-22s %s" % (name, "CAUGHT" if caught else "SURVIVED"))
                if not caught:
                    failed.append("mutant:" + name)
    print("host_install_chunk_test: %s" % ("green" if not failed else "FAILURES: " + ", ".join(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
