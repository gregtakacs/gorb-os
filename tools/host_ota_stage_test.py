#!/usr/bin/env python3
"""om-fw-2-stager (OM-F2): the firmware stager's contract, checked on the host.

Three things are pinned here that no ESP-IDF build can see:

1. THE DECISION TABLE — orb_ota_policy_decide() is compiled verbatim on host
   gcc (it and orb_version.c are pure C) and driven over every (policy,
   order) pair. LAN keeps the K1-2 ladder: newer is allowed, the identical
   stamp is refused outright, anything else goes to the knob. SITE is the
   one door with no knob: only a provably newer image is allowed; every
   other order is a refusal, and the refusal has a sentence.

2. THE FIVE SENTENCES — the stager's table, main/net/words.en.json, and the
   lint below must agree word for word. orb-manager reads the JSON; the orb
   says the table; if they ever drift, a refusal on the glass is not the
   refusal in the hub. That is what this pins.

3. THE SHAPES — the ladder moved out of orb_net.c whole (the caller must not
   keep a confirm, a signature check or a boot commit of its own), the site
   offer's pair is checked before any stage exists, and the two files are
   registered in main/CMakeLists.txt.

4. THE DRIVEN LADDER (review fixes F1, F3) — orb_ota_stage.c compiled verbatim
   against a RAM flash, a real SHA-256 and a scripted signature core, driven
   begin -> feed -> finish -> abort the way both callers drive it (h_ota_body's
   write window, and fetch_firmware's sink pushing its own buffer) over every
   image size and chunking listed in CHUNKINGS/SIZES, under LAN and SITE: a good
   image must reach "200 OK" with the slot holding exactly its bytes and
   committed; every refusal must still refuse and release the door, the handle
   and the glass.

Run with --mutations to check the checks: each mutant breaks one promise in a
copy of the sources, and every mutant must be caught.
"""
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STAGER = os.path.join(ROOT, "main", "net", "orb_ota_stage.c")
POLICY = os.path.join(ROOT, "main", "net", "orb_ota_policy.c")
POLICY_H = os.path.join(ROOT, "main", "net", "orb_ota_policy.h")
VERSION = os.path.join(ROOT, "main", "sign", "orb_version.c")
NET = os.path.join(ROOT, "main", "net", "orb_net.c")
WORDS = os.path.join(ROOT, "main", "net", "words.en.json")
CMAKE = os.path.join(ROOT, "main", "CMakeLists.txt")

MUTATE = "--mutations" in sys.argv

FAILS = []


def say(cond, msg):
    print(("ok    " if cond else "FAIL  ") + msg)
    if not cond:
        FAILS.append(msg)
    return cond


def read(path):
    return open(path, encoding="utf-8").read()


# ---- 1. the compiled decision table ----------------------------------------------

TABLE_MAIN = r"""
#include <stdio.h>
#include "orb_ota_policy.h"
int main(void) {
    static const orb_ota_policy_t ps[2] = {ORB_OTA_LAN, ORB_OTA_SITE};
    static const orb_ver_order_t os[3] = {ORB_VER_NEWER, ORB_VER_IDENTICAL, ORB_VER_ASK};
    for (int p = 0; p < 2; p++)
        for (int o = 0; o < 3; o++)
            printf("%d %d %d\n", ps[p], os[o], (int)orb_ota_policy_decide(ps[p], os[o]));
    return 0;
}
"""

# the table the spec fixes: F-D2.1 (LAN = the K1-2 ladder) and F-D2.2 (SITE =
# only a provably newer image; everything else is the one sentence).
EXPECT = {
    (0, 1): "0",   # LAN,  NEWER      -> ALLOW
    (0, 2): "2",   # LAN,  IDENTICAL  -> REFUSE_SAME
    (0, 3): "1",   # LAN,  ASK        -> ASK_KNOB
    (1, 1): "0",   # SITE, NEWER      -> ALLOW
    (1, 2): "2",   # SITE, IDENTICAL  -> REFUSE_SAME
    (1, 3): "3",   # SITE, ASK        -> REFUSE_NOT_NEWER
}
NAMES = {"0": "ALLOW", "1": "ASK_KNOB", "2": "REFUSE_SAME", "3": "REFUSE_NOT_NEWER"}
ORD_NAME = {1: "NEWER", 2: "IDENTICAL", 3: "ASK"}


def build_table(sources):
    """Compile policy.c (+ orb_version.c) verbatim with a table driver; return rows."""
    with tempfile.TemporaryDirectory() as d:
        c, exe = os.path.join(d, "t.c"), os.path.join(d, "t")
        open(c, "w").write(TABLE_MAIN)
        cmd = ["gcc", "-std=c11", "-Wall", "-Wextra", "-Werror",
               "-I", os.path.join(ROOT, "main", "net"),
               "-I", os.path.join(ROOT, "main", "sign"),
               "-o", exe, c] + sources
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode:
            say(False, "policy does not compile on host:\n" + r.stderr)
            return None
        out = subprocess.run([exe], capture_output=True, text=True)
        rows = {}
        for line in out.stdout.strip().splitlines():
            p, o, dec = line.split()
            rows[(int(p), int(o))] = dec
        return rows


def table_checks():
    rows = build_table([POLICY, VERSION])
    if rows is None:
        return
    for (p, o), want in sorted(EXPECT.items()):
        got = rows.get((p, o), "?")
        say(got == want,
            "decide(%s, %s) -> %s%s" % (["LAN", "SITE"][p], ORD_NAME[o],
                                        NAMES.get(got, "?"),
                                        "" if got == want else "  (want " + NAMES[want] + ")"))


# ---- 2. the five sentences --------------------------------------------------------

SENTENCES = {
    "orb.link.ota-not-newer": "not newer than the running firmware",
    "orb.link.ota-not-offered": "the image is not the version offered",
    "orb.link.ota-damaged": "the download is damaged",
    "orb.link.ota-unsigned": "not signed by a release key this orb trusts",
    "orb.link.ota-too-large": "too large for this orb's update slot",
}


def stager_sentence_table(src):
    """{json key: sentence} straight out of the stager's two tables, joined by enum name."""
    knames = dict((m.group(2), m.group(1)) for m in re.finditer(
        r"\[ORB_OTA_W_([A-Z_]+)\]\s*=\s*\"(orb\.link\.ota-[a-z-]+)\"", src))
    wnames = dict((m.group(1), m.group(2)) for m in re.finditer(
        r"\[ORB_OTA_W_([A-Z_]+)\]\s*=\s*\"(not [^\"]*|the [^\"]*|too [^\"]*)\"", src))
    return dict((key, wnames.get(name)) for key, name in knames.items())


def sentence_checks():
    src = read(STAGER)
    table = stager_sentence_table(src)
    say(len(table) == 5 and all(v for v in table.values()),
        "the stager declares all five why keys and all five sentences (%d paired)" % len(table))
    words = json.loads(read(WORDS))
    for key, text in sorted(SENTENCES.items()):
        say(table.get(key) == text, "the stager says %r for %s" % (text, key))
        say(key in words and words[key].get("text") == text,
            "words.en.json says %r for %s" % (text, key))
    say(sorted(table) == sorted(SENTENCES),
        "the stager's five keys are exactly the pinned five, nothing extra")
    say(re.search(r'\{\\"error\\":\\"refused\\",\\"code\\":\\"%s\\",\\"message\\":\\"%s\\"', src) is not None,
        "a site refusal body carries error, code and message in one shape")


# ---- 3. the shapes ----------------------------------------------------------------

def stager_shape_checks():
    src = read(STAGER)
    gate = src.find("static void ota_stage_gate(")
    begin = src.find("esp_err_t orb_ota_stage_begin(")
    finish = src.find("esp_err_t orb_ota_stage_finish(")
    say(0 < begin < gate < finish, "begin gates before finish, in file order")

    # F-D2.2: the pair is checked while `*out` is still NULL — no stage exists
    # for an offer that cannot name itself.
    pair = src.find("site_pair_ok(", begin)
    first_rej = min(x for x in (src.find("st_reject", begin), src.find("st_send", begin)) if x > 0)
    say(begin < pair < first_rej,
        "begin checks the site pair BEFORE it can answer, erase or claim the door")
    pf = src[src.find("static bool site_pair_ok"):]
    pf = pf[:pf.find("\n}\n") + 3]
    say(re.search(r"strlen\(want_sha\)\s*!=\s*64", pf) is not None,
        "site_pair_ok demands the sha half at exactly 64 chars")
    say(re.search(r"c\s*>=\s*'0'.*c\s*<=\s*'9'", pf) is not None and "'a'" in pf and "'f'" in pf,
        "site_pair_ok checks the sha is lowercase hex, not merely 64 bytes wide")
    say(re.search(r"!want_version\s*\|\|\s*!want_version\[0\]", pf) is not None,
        "site_pair_ok demands the version half is present and not empty")

    # the knob lives behind the policy, not behind a caller
    # F5: the OTA's ask is the keep ask (a yes leaves the glass on home for the park)
    ask = src.find("orb_confirm_ask_keep(")
    say(0 < gate < ask and src.count("orb_confirm_ask(") == 0 and src.count("orb_confirm_ask_keep(") == 1,
        "the only orb_confirm_ask call sits inside the gate")
    say(src.find("orb_ota_policy_decide") < ask,
        "the gate asks only where orb_ota_policy_decide says ASK_KNOB")
    # the decide() call is real, and the switch that routes its answer is glued
    # to it: a rename or a detached ask must not pass.
    dec = re.search(r"switch\s*\(\s*orb_ota_policy_decide\s*\(", src)
    say(bool(dec) and dec.start() < src.find("orb_confirm_ask_keep("),
        "the gate switches on the live orb_ota_policy_decide() call BEFORE the knob")

    # one stage: the struct is a single static, the flag moved in with the ladder
    say(re.search(r"EXT_RAM_BSS_ATTR static struct orb_ota_stage s_one", src) is not None,
        "the one stage struct is a single PSRAM static")
    say(re.search(r"static bool s_ota_busy", src) is not None,
        "the busy flag lives in the stager")

    # the ladder never speaks httpd: the caller owns the request (comments may
    # say the word; code may not).
    code = re.sub(r"/\*.*?\*/", " ", re.sub(r"//[^\n]*", "", src), flags=re.S)
    say("httpd_req" not in code and "httpd_resp" not in code and "httpd_" not in code,
        "no httpd call or type crosses the stager")

    # every site refusal marks refused, releases the door, and logs the sentence
    rf = src[src.find("static const char *st_refuse_site"):]
    rf = rf[:rf.find("\n}\n") + 3]
    for needle, why in (("orb_restart_ota_mark(\"refused\")", "marks refused (F8)"),
                        ("s_ota_busy = false", "releases the door"),
                        ("esp_partition_erase_range", "erases a half-written first sector"),
                        ("ESP_LOGW", "logs the refusal")):
        say(needle in rf, "st_refuse_site %s" % why)

    # no reboot anywhere in the stager
    say("esp_restart" not in src, "the stager never reboots the orb")

    # F8 marks, the moved ladder's words
    marks = set(m.group(1) for m in re.finditer(r"orb_restart_ota_(?:mark|stage)\(\"([a-z]+)\"", src))
    for w in ("receiving", "asking", "erasing", "writing", "verifying", "staged", "refused", "unstaged"):
        say(w in marks, "the F8 stage word %r moved with the ladder" % w)

    # D53: the take-back keeps the same promises every terminal path makes
    un = src[src.find("esp_err_t orb_ota_stage_unstage"):]
    un = un[:un.find("\n}\n") + 3]
    say("if (s_ota_busy)" in un and "esp_ota_set_boot_partition(run)" in un
        and "esp_partition_erase_range(boot, 0, 4096)" in un
        and 'orb_restart_ota_mark("unstaged")' in un
        and "if (boot == run)" in un,
        "orb_ota_stage_unstage refuses an open stage, boots back to the running image, erases "
        "the staged slot's first sector when that call fails, marks the take-back, and touches "
        "no flash when nothing is staged (D53)")


def caller_checks():
    src = read(NET)
    lo = src.find("static esp_err_t h_ota_body(")
    hi = src.find("static esp_err_t h_ota(")
    say(0 < lo < hi, "h_ota_body and its h_ota bracket are both still in orb_net.c")
    body = src[lo:hi]
    for needle in ("X-Orb-Want-Version", "X-Orb-Want-Sha256", "X-Orb-OTA-Policy"):
        say(body.count(needle) == 2,
            "the caller probes and reads %s once each, in that order" % needle)
        i_probe, i_get = body.find(needle), body.rfind(needle)
        say(0 <= i_probe < i_get
            and "hdr_value_len" in body[i_probe - 30:i_probe]
            and "hdr_value_str" in body[i_get - 40:i_get],
            "%s: the length probe precedes the str read" % needle)
    say('strcmp(pol, "site")' in body,
        "only the literal word site selects the site door")
    say("orb_ota_stage_begin(" in body and "orb_ota_stage_feed(" in body
        and "orb_ota_stage_finish(" in body and "orb_ota_stage_abort(" in body,
        "the caller drives the stager through begin/feed/finish/abort")
    for needle in ("orb_confirm_ask", "orb_sig_fw_check", "esp_ota_begin",
                   "esp_ota_set_boot_partition", "ota_too_large_body"):
        say(needle not in body, "the caller keeps no %s of its own" % needle)
    say(body.count("httpd_req_recv(") == 1,
        "the caller reads the body through exactly one httpd_req_recv (the gate's macro)")
    say('httpd_resp_set_hdr(req, "Cache-Control", "no-store")' in body,
        "the caller still answers no-store (the io_heavy bracket is h_ota's own)")
    say(body.count("orb_ota_stage_abort(") >= 2,
        "the caller releases the stage on both the dead-client path and the end")
    say('#include "orb_ota_stage.h"' in src, "orb_net.c includes the stager")


def cmake_checks():
    s = read(CMAKE)
    for rel in ("net/orb_ota_stage.c", "net/orb_ota_policy.c"):
        row = [l for l in s.splitlines() if re.search(r'^\s*"%s"$' % rel, l)]
        say(bool(row), "%s is a live source row in main/CMakeLists.txt" % rel)


# ---- 4. the driven ladder (review fixes F1, F3) -------------------------------------
#
# orb_ota_stage.c compiled VERBATIM (a byte-identical copy beside the shims, so its
# quoted includes find the shims and not main/net's real headers) against a flash
# that is a RAM slot, an esp_ota_* that erases and writes it, a real streaming
# SHA-256, and a scripted orb_sig whose version read and signature check go through
# the stager's own readers. The driver then does what the two callers do:
#
#   window  h_ota_body's loop: recv into orb_ota_stage_write_window(), feed that.
#   push    fetch_firmware's sink: the caller's own buffer, any chunk size.
#
# and reads the answer the way they do. A good image must reach "200 OK" and a
# committed slot holding exactly its bytes, under LAN and SITE, for every chunking.

STAGE_SHIMS = {
    "esp_err.h": r"""#pragma once
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_FAIL -1
#define ESP_ERR_NO_MEM 0x101
#define ESP_ERR_INVALID_ARG 0x102
#define ESP_ERR_INVALID_STATE 0x103
#define ESP_ERR_INVALID_SIZE 0x104
#define ESP_ERR_NOT_FOUND 0x105
#define ESP_ERR_OTA_VALIDATE_FAILED 0x1503
#define ESP_ERR_OTA_ROLLBACK_INVALID_STATE 0x1508
const char *esp_err_to_name(esp_err_t e);
""",
    "esp_app_desc.h": r"""#pragma once
typedef struct { char version[32]; } esp_app_desc_t;
const esp_app_desc_t *esp_app_get_description(void);
""",
    "esp_heap_caps.h": r"""#pragma once
#include <stddef.h>
#include <stdint.h>
#define MALLOC_CAP_SPIRAM 1u
#define MALLOC_CAP_8BIT 2u
#define MALLOC_CAP_INTERNAL 4u
#define EXT_RAM_BSS_ATTR
void *heap_caps_malloc(size_t n, uint32_t caps);
size_t heap_caps_get_free_size(uint32_t caps);
size_t heap_caps_get_largest_free_block(uint32_t caps);
size_t heap_caps_get_minimum_free_size(uint32_t caps);
int heap_caps_monitor_local_minimum_free_size_start(void);
int heap_caps_monitor_local_minimum_free_size_stop(void);
""",
    "esp_timer.h": r"""#pragma once
#include <stdint.h>
int64_t esp_timer_get_time(void);
""",
    "display.h": r"""#pragma once
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"
#include <stdbool.h>
size_t display_dma_borrow_counted(bool *held);
esp_err_t display_dma_return(void);
uint32_t display_frames(void);
""",
    "orb_boot_overlay.h": r"""#pragma once
#include <stdint.h>
uint32_t orb_boot_overlay_frames(void);
""",
    "esp_log.h": r"""#pragma once
#include <stdio.h>
/* every info line also reaches the driver, which counts the OTA1 lines a case printed */
void g_logi_hook(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
#define ESP_LOGI(t, ...) (fprintf(stderr, "I %s: ", t), fprintf(stderr, __VA_ARGS__), fputc('\n', stderr), g_logi_hook(__VA_ARGS__))
#define ESP_LOGW(t, ...) (fprintf(stderr, "W %s: ", t), fprintf(stderr, __VA_ARGS__), fputc('\n', stderr))
#define ESP_LOGE(t, ...) (fprintf(stderr, "E %s: ", t), fprintf(stderr, __VA_ARGS__), fputc('\n', stderr))
""",
    "esp_partition.h": r"""#pragma once
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"
typedef struct { int subtype; uint32_t address; uint32_t size; const char *label; } esp_partition_t;
esp_err_t esp_partition_read(const esp_partition_t *p, size_t off, void *dst, size_t n);
esp_err_t esp_partition_erase_range(const esp_partition_t *p, size_t off, size_t n);
""",
    "esp_ota_ops.h": r"""#pragma once
#include "esp_partition.h"
typedef uint32_t esp_ota_handle_t;
const esp_partition_t *esp_ota_get_running_partition(void);
const esp_partition_t *esp_ota_get_next_update_partition(const esp_partition_t *start);
esp_err_t esp_ota_begin(const esp_partition_t *p, size_t size, esp_ota_handle_t *out);
esp_err_t esp_ota_write(esp_ota_handle_t h, const void *buf, size_t n);
esp_err_t esp_ota_end(esp_ota_handle_t h);
esp_err_t esp_ota_abort(esp_ota_handle_t h);
esp_err_t esp_ota_set_boot_partition(const esp_partition_t *p);
const esp_partition_t *esp_ota_get_boot_partition(void);
""",
    "mbedtls/sha256.h": r"""#pragma once
#include <stddef.h>
#include <stdint.h>
typedef struct { uint32_t h[8]; uint64_t len; uint8_t blk[64]; size_t n; } mbedtls_sha256_context;
void mbedtls_sha256_init(mbedtls_sha256_context *c);
int  mbedtls_sha256_starts(mbedtls_sha256_context *c, int is224);
int  mbedtls_sha256_update(mbedtls_sha256_context *c, const unsigned char *d, size_t n);
int  mbedtls_sha256_finish(mbedtls_sha256_context *c, unsigned char out[32]);
void mbedtls_sha256_free(mbedtls_sha256_context *c);
int  mbedtls_sha256(const unsigned char *in, size_t n, unsigned char out[32], int is224);
""",
    "orb_auth.h": r"""#pragma once
#include <stddef.h>
int orb_auth_glass_busy_json(const char *target, char *out, size_t cap);
""",
    "orb_boot_words.h": r"""#pragma once
typedef enum { ORB_BOOT_UPLOAD_UPDATING = 1, ORB_BOOT_UPLOAD_FAILED } orb_boot_word_id_t;
const char *orb_boot_word(orb_boot_word_id_t id);
""",
    "orb_confirm.h": r"""#pragma once
#include <stdint.h>
#define ORB_CONFIRM_WAIT_MS 60000
#define ORB_CONFIRM_BODY_MAX 160
#include <stdbool.h>
typedef enum { ORB_CONFIRM_YES = 1, ORB_CONFIRM_NO, ORB_CONFIRM_TIMEOUT, ORB_CONFIRM_BUSY } orb_confirm_t;
orb_confirm_t orb_confirm_ask(const char *title, const char *body, uint32_t wait_ms);
orb_confirm_t orb_confirm_ask_keep(const char *title, const char *body, uint32_t wait_ms, bool *took);
bool orb_confirm_would_busy(void);
""",
    "orb_restart.h": r"""#pragma once
#include <stdint.h>
void orb_restart_ota_stage(const char *stage, uint32_t done, uint32_t total);
void orb_restart_ota_mark(const char *stage);
""",
    "orb_sig.h": r"""#pragma once
#include <stddef.h>
#include <stdint.h>
typedef int (*orb_sig_read_fn)(void *ctx, size_t off, void *dst, size_t n);
typedef enum { ORB_SIG_OK = 0, ORB_SIG_UNSIGNED, ORB_SIG_UNTRUSTED, ORB_SIG_DAMAGED } orb_sig_result_t;
typedef struct { orb_sig_result_t result; int role; char why[112]; } orb_sig_verdict_t;
typedef enum { ORB_KEY_RELEASE = 1, ORB_KEY_APP = 2 } orb_key_role_t;
typedef struct { orb_key_role_t role; } orb_trusted_key_t;
extern const orb_trusted_key_t orb_trusted_keys[];
extern const size_t orb_trusted_keys_n;
int  orb_sig_fw_version(orb_sig_read_fn rd, void *ctx, size_t file_len, char out[32]);
void orb_sig_fw_check(orb_sig_read_fn rd, void *ctx, size_t file_len,
                      const orb_trusted_key_t *keys, size_t n_keys, orb_sig_verdict_t *v);
const char *orb_sig_result_name(orb_sig_result_t r);
""",
    "orb_sigstore.h": r"""#pragma once
void orb_sigstore_downlog(const char *kind, const char *from, const char *to);
""",
    "orb_theme.h": r"""#pragma once
#include <stdbool.h>
#include <stdint.h>
bool orb_theme_upload_park(uint32_t total, const char *stage);
void orb_theme_upload_progress(uint32_t done, uint32_t total);
void orb_theme_upload_unpark(void);
bool orb_theme_upload_park_after_card(uint32_t total, const char *stage, bool took);
void orb_theme_upload_unpark_after(const char *stage, uint32_t hold_ms);
""",
    "orb_tls_mem.h": r"""#pragma once
void orb_tls_mem_psram_begin(void);
void orb_tls_mem_psram_end(void);
""",
    # strlcpy is glibc >= 2.38 only; the sandbox image is older (see SANDBOX_SKIP)
    "stage_prelude.h": r"""#pragma once
#include <string.h>
#include <stddef.h>
#if defined(__GLIBC__) && (__GLIBC__ < 2 || (__GLIBC__ == 2 && __GLIBC_MINOR__ < 38))
static inline size_t stage_strlcpy(char *d, const char *s, size_t n)
{
    const size_t l = strlen(s);
    if (n) { const size_t c = l < n - 1 ? l : n - 1; memcpy(d, s, c); d[c] = '\0'; }
    return l;
}
#define strlcpy stage_strlcpy
#endif
""",
}

# The platform, in RAM. The slot is a byte array; erase is 0xFF; an esp_ota handle
# writes it in order. The image's "signature" is a 16-byte trailer the check reads
# through the stager's own slot reader, every byte of it; the version read goes
# through the stager's buffered-head reader at the descriptor's real offsets.
STAGE_PLATFORM_C = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "esp_app_desc.h"
#include "esp_heap_caps.h"
#include "esp_ota_ops.h"
#include "mbedtls/sha256.h"
#include "orb_auth.h"
#include "orb_boot_words.h"
#include "orb_confirm.h"
#include "orb_restart.h"
#include "orb_sig.h"
#include "orb_sigstore.h"
#include "orb_theme.h"
#include "orb_tls_mem.h"

#define SLOT_SIZE (64u * 1024u)
uint8_t g_slot[SLOT_SIZE];
static const esp_partition_t P0 = { 0x10, 0x10000, SLOT_SIZE, "ota_0" };
static const esp_partition_t P1 = { 0x11, 0x30000, SLOT_SIZE, "ota_1" };
int g_open_handles, g_boot_set, g_asks, g_parked, g_erases;
/* D53: the boot partition moves (set_boot_partition), a take-back marks its stage
 * word, and the call itself can be scripted to fail (g_set_boot_fail). */
static const esp_partition_t *g_boot = &P0;
int g_set_boot_fail;
char g_mark[16];
/* IDF's stack check, stubbed: every main-flash operation freezes the cache and asserts the
 * caller's stack is internal (esp_cache_utils.c s_task_stack_is_sane_when_cache_frozen). A
 * harness thread that stands for a PSRAM-stack task sets g_psram_stack; each flash shim below
 * counts the call it would have panicked on. Unset (this suite), nothing changes. */
__thread int g_psram_stack;
int g_frozen_on_psram;
#define FLASH_OP() do { if (g_psram_stack) __atomic_fetch_add(&g_frozen_on_psram, 1, __ATOMIC_SEQ_CST); } while (0)
orb_confirm_t g_knob = ORB_CONFIRM_YES;
esp_app_desc_t g_desc = { "v1.0.0" };
static size_t s_wr;

const char *esp_err_to_name(esp_err_t e) { static char b[16]; snprintf(b, sizeof b, "0x%x", (unsigned)e); return b; }
const esp_app_desc_t *esp_app_get_description(void) { return &g_desc; }
void *heap_caps_malloc(size_t n, uint32_t caps) { (void)caps; return malloc(n); }
/* OTA1's heap reads, scripted: a pool that dips while the slot is written, and a monitor
 * that is on between its start and stop (g_mon_busy: someone else holds it). */
size_t g_free = 20000;
int g_mon, g_mon_busy, g_mon_starts;
size_t heap_caps_get_free_size(uint32_t caps) { (void)caps; return g_free; }
size_t heap_caps_get_largest_free_block(uint32_t caps) { (void)caps; return g_free / 2; }
size_t heap_caps_get_minimum_free_size(uint32_t caps) { (void)caps; return g_mon ? 4321 : 1111; }
int heap_caps_monitor_local_minimum_free_size_start(void)
{
    if (g_mon || g_mon_busy) return ESP_FAIL;
    g_mon = 1; g_mon_starts++;
    return ESP_OK;
}
int heap_caps_monitor_local_minimum_free_size_stop(void) { if (!g_mon) return ESP_FAIL; g_mon = 0; return ESP_OK; }
static int64_t s_now;
int64_t esp_timer_get_time(void) { return s_now += 1000; }   /* 1 ms a read */
/* The tile ring: lent, then returned once per loan. g_ring_lend: what a borrow hands over. */
size_t g_ring_lend = 18640;
int g_lent, g_lends, g_ring_parked_when_lent;
/* g_ring_nested: the card already holds the loan, so this one is nested: 0 B, but counted. */
int g_ring_nested;
size_t display_dma_borrow_counted(bool *held)
{
    *held = false;
    if (g_ring_nested) { *held = true; g_lent++; g_lends++; return 0; }
    if (!g_ring_lend) return 0;
    *held = true; g_lent++; g_lends++;
    return g_ring_lend;
}
esp_err_t display_dma_return(void) { g_lent--; return ESP_OK; }
uint32_t display_frames(void) { return 0; }
uint32_t orb_boot_overlay_frames(void) { return 0; }
/* Every info line: the OTA1 ones counted, the last one kept (the driver reads both). */
#include <stdarg.h>
int g_ota1;
char g_ota1_line[400];
void g_logi_hook(const char *fmt, ...)
{
    char b[400];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(b, sizeof b, fmt, ap);
    va_end(ap);
    if (!strncmp(b, "OTA1 ", 5)) { g_ota1++; snprintf(g_ota1_line, sizeof g_ota1_line, "%s", b); }
}
/* Every esp_ota_write: the largest piece, whether each one sat on the page grid, and
 * whether its source was the stager's own page (never the caller's chunk). */
size_t g_wr_max, g_wr_calls;
int g_wr_off_grid;

esp_err_t esp_partition_read(const esp_partition_t *p, size_t off, void *dst, size_t n)
{
    FLASH_OP();
    if (p != &P1 || off > SLOT_SIZE || n > SLOT_SIZE - off) return ESP_FAIL;
    memcpy(dst, g_slot + off, n);
    return ESP_OK;
}
esp_err_t esp_partition_erase_range(const esp_partition_t *p, size_t off, size_t n)
{
    FLASH_OP();
    if (p != &P1 && p != &P0) return ESP_FAIL;      /* D53: unstage erases the staged slot */
    if (off > SLOT_SIZE || n > SLOT_SIZE - off) return ESP_FAIL;
    memset(g_slot + off, 0xFF, n);
    g_erases++;
    return ESP_OK;
}
const esp_partition_t *esp_ota_get_running_partition(void) { return &P0; }
const esp_partition_t *esp_ota_get_boot_partition(void) { return g_boot; }
const esp_partition_t *esp_ota_get_next_update_partition(const esp_partition_t *s) { (void)s; return &P1; }
esp_err_t esp_ota_begin(const esp_partition_t *p, size_t size, esp_ota_handle_t *out)
{
    FLASH_OP();
    if (p != &P1 || size > SLOT_SIZE || g_open_handles) return ESP_FAIL;
    memset(g_slot, 0xFF, (size + 4095u) & ~4095u);
    s_wr = 0;
    g_open_handles++;
    *out = 7;
    return ESP_OK;
}
esp_err_t esp_ota_write(esp_ota_handle_t h, const void *buf, size_t n)
{
    FLASH_OP();
    if (h != 7 || !g_open_handles || n > SLOT_SIZE - s_wr) return ESP_FAIL;
    if (n > g_wr_max) g_wr_max = n;
    if ((s_wr % 256u) + n > 256u) g_wr_off_grid++;     /* a piece that crosses a page */
    g_wr_calls++;
    memcpy(g_slot + s_wr, buf, n);
    s_wr += n;
    return ESP_OK;
}
esp_err_t esp_ota_end(esp_ota_handle_t h)
{
    FLASH_OP();
    if (h != 7 || !g_open_handles) return ESP_ERR_INVALID_ARG;
    g_open_handles--;
    return g_slot[0] == 0xE9 ? ESP_OK : ESP_ERR_OTA_VALIDATE_FAILED;
}
esp_err_t esp_ota_abort(esp_ota_handle_t h)
{
    if (h != 7 || !g_open_handles) return ESP_ERR_INVALID_ARG;
    g_open_handles--;
    return ESP_OK;
}
esp_err_t esp_ota_set_boot_partition(const esp_partition_t *p)
{
    FLASH_OP();
    if (p != &P1 && p != &P0) return ESP_ERR_INVALID_ARG;
    if (g_set_boot_fail && p == &P0) return ESP_FAIL;   /* D53: the take-back, scripted to stick */
    g_boot = p;
    g_boot_set = p == &P1;
    return ESP_OK;
}

/* ---- SHA-256, FIPS 180-4, streaming ---- */
static const uint32_t K[64] = {
    0x428a2f98u,0x71374491u,0xb5c0fbcfu,0xe9b5dba5u,0x3956c25bu,0x59f111f1u,0x923f82a4u,0xab1c5ed5u,
    0xd807aa98u,0x12835b01u,0x243185beu,0x550c7dc3u,0x72be5d74u,0x80deb1feu,0x9bdc06a7u,0xc19bf174u,
    0xe49b69c1u,0xefbe4786u,0x0fc19dc6u,0x240ca1ccu,0x2de92c6fu,0x4a7484aau,0x5cb0a9dcu,0x76f988dau,
    0x983e5152u,0xa831c66du,0xb00327c8u,0xbf597fc7u,0xc6e00bf3u,0xd5a79147u,0x06ca6351u,0x14292967u,
    0x27b70a85u,0x2e1b2138u,0x4d2c6dfcu,0x53380d13u,0x650a7354u,0x766a0abbu,0x81c2c92eu,0x92722c85u,
    0xa2bfe8a1u,0xa81a664bu,0xc24b8b70u,0xc76c51a3u,0xd192e819u,0xd6990624u,0xf40e3585u,0x106aa070u,
    0x19a4c116u,0x1e376c08u,0x2748774cu,0x34b0bcb5u,0x391c0cb3u,0x4ed8aa4au,0x5b9cca4fu,0x682e6ff3u,
    0x748f82eeu,0x78a5636fu,0x84c87814u,0x8cc70208u,0x90befffau,0xa4506cebu,0xbef9a3f7u,0xc67178f2u };
#define ROR(x,n) (((x) >> (n)) | ((x) << (32 - (n))))
static void sha_round(uint32_t *h, const uint8_t *b)
{
    uint32_t w[64];
    for (int t = 0; t < 16; t++)
        w[t] = ((uint32_t)b[t*4] << 24) | ((uint32_t)b[t*4+1] << 16) | ((uint32_t)b[t*4+2] << 8) | b[t*4+3];
    for (int t = 16; t < 64; t++)
        w[t] = w[t-16] + (ROR(w[t-15],7) ^ ROR(w[t-15],18) ^ (w[t-15] >> 3)) + w[t-7]
             + (ROR(w[t-2],17) ^ ROR(w[t-2],19) ^ (w[t-2] >> 10));
    uint32_t a=h[0],bb=h[1],c=h[2],d=h[3],e=h[4],f=h[5],g=h[6],hh=h[7];
    for (int t = 0; t < 64; t++) {
        const uint32_t t1 = hh + (ROR(e,6) ^ ROR(e,11) ^ ROR(e,25)) + ((e & f) ^ (~e & g)) + K[t] + w[t];
        const uint32_t t2 = (ROR(a,2) ^ ROR(a,13) ^ ROR(a,22)) + ((a & bb) ^ (a & c) ^ (bb & c));
        hh=g; g=f; f=e; e=d+t1; d=c; c=bb; bb=a; a=t1+t2;
    }
    h[0]+=a; h[1]+=bb; h[2]+=c; h[3]+=d; h[4]+=e; h[5]+=f; h[6]+=g; h[7]+=hh;
}
void mbedtls_sha256_init(mbedtls_sha256_context *c) { memset(c, 0, sizeof *c); }
int mbedtls_sha256_starts(mbedtls_sha256_context *c, int is224)
{
    static const uint32_t H0[8] = { 0x6a09e667u,0xbb67ae85u,0x3c6ef372u,0xa54ff53au,
                                    0x510e527fu,0x9b05688cu,0x1f83d9abu,0x5be0cd19u };
    if (is224) return -1;
    memcpy(c->h, H0, sizeof H0); c->len = 0; c->n = 0;
    return 0;
}
int mbedtls_sha256_update(mbedtls_sha256_context *c, const unsigned char *d, size_t n)
{
    c->len += n;
    while (n) {
        size_t k = 64 - c->n; if (k > n) k = n;
        memcpy(c->blk + c->n, d, k); c->n += k; d += k; n -= k;
        if (c->n == 64) { sha_round(c->h, c->blk); c->n = 0; }
    }
    return 0;
}
int mbedtls_sha256_finish(mbedtls_sha256_context *c, unsigned char out[32])
{
    const uint64_t bits = c->len * 8u;
    static const unsigned char pad = 0x80, z = 0;
    mbedtls_sha256_update(c, &pad, 1);
    while (c->n != 56) mbedtls_sha256_update(c, &z, 1);
    unsigned char L[8];
    for (int i = 0; i < 8; i++) L[i] = (unsigned char)(bits >> (56 - 8 * i));
    mbedtls_sha256_update(c, L, 8);
    for (int i = 0; i < 8; i++) {
        out[i*4] = (unsigned char)(c->h[i] >> 24); out[i*4+1] = (unsigned char)(c->h[i] >> 16);
        out[i*4+2] = (unsigned char)(c->h[i] >> 8); out[i*4+3] = (unsigned char)c->h[i];
    }
    return 0;
}
void mbedtls_sha256_free(mbedtls_sha256_context *c) { memset(c, 0, sizeof *c); }
int mbedtls_sha256(const unsigned char *in, size_t n, unsigned char out[32], int is224)
{
    mbedtls_sha256_context c;
    mbedtls_sha256_init(&c);
    if (mbedtls_sha256_starts(&c, is224)) return -1;
    mbedtls_sha256_update(&c, in, n);
    return mbedtls_sha256_finish(&c, out);
}

/* ---- the signing core's two calls, scripted on the image's own bytes ---- */
const orb_trusted_key_t orb_trusted_keys[] = { { ORB_KEY_RELEASE } };
const size_t orb_trusted_keys_n = 1;
int orb_sig_fw_version(orb_sig_read_fn rd, void *ctx, size_t file_len, char out[32])
{
    uint8_t m[4], v[32];
    if (file_len < 80 || rd(ctx, 0, m, 1) || m[0] != 0xE9) return -1;
    if (rd(ctx, 32, m, 4) || !(m[0] == 0x32 && m[1] == 0x54 && m[2] == 0xCD && m[3] == 0xAB)) return -1;
    if (rd(ctx, 48, v, 32) || !memchr(v, 0, 32) || !v[0]) return -1;
    memcpy(out, v, 32);
    return 0;
}
void orb_sig_fw_check(orb_sig_read_fn rd, void *ctx, size_t file_len,
                      const orb_trusted_key_t *keys, size_t n_keys, orb_sig_verdict_t *v)
{
    (void)keys; (void)n_keys;
    memset(v, 0, sizeof *v);
    uint8_t b[512], tail[16];
    for (size_t off = 0; off < file_len; off += sizeof b) {     /* every byte, through the reader */
        const size_t n = file_len - off < sizeof b ? file_len - off : sizeof b;
        if (rd(ctx, off, b, n)) { v->result = ORB_SIG_DAMAGED; snprintf(v->why, sizeof v->why, "read"); return; }
    }
    if (file_len < 16 || rd(ctx, file_len - 16, tail, 16) || memcmp(tail, "ORB-TEST-SIGNED!", 16)) {
        v->result = ORB_SIG_UNTRUSTED;
        snprintf(v->why, sizeof v->why, "no trusted block");
        return;
    }
    v->result = ORB_SIG_OK;
    v->role = ORB_KEY_RELEASE;
}
const char *orb_sig_result_name(orb_sig_result_t r) { return r == ORB_SIG_OK ? "ok" : "untrusted"; }

int orb_auth_glass_busy_json(const char *t, char *out, size_t cap) { (void)t; return snprintf(out, cap, "{\"error\":\"confirm_busy\"}"); }
const char *orb_boot_word(orb_boot_word_id_t id) { return id == ORB_BOOT_UPLOAD_FAILED ? "Update failed" : "updating"; }
int g_ask_lent;   /* the knob asked while the ring was lent: its card could not be drawn */
orb_confirm_t orb_confirm_ask(const char *t, const char *b, uint32_t w) { (void)t; (void)b; (void)w; g_asks++; if (g_lent) g_ask_lent++; return g_knob; }
/* F5: the OTA's ask keeps the glass on a yes; the card "took" the glass off the clock. */
int g_kept_park_took, g_fail_frames, g_staged_holds;
char g_last_hold_word[48];
orb_confirm_t orb_confirm_ask_keep(const char *t, const char *b, uint32_t w, bool *took) { if (took) *took = g_knob == ORB_CONFIRM_YES; return orb_confirm_ask(t, b, w); }
void orb_restart_ota_stage(const char *s, uint32_t d, uint32_t t) { (void)s; (void)d; (void)t; }
void orb_restart_ota_mark(const char *s) { snprintf(g_mark, sizeof g_mark, "%s", s); }
void orb_sigstore_downlog(const char *k, const char *f, const char *t) { (void)k; (void)f; (void)t; }
bool orb_theme_upload_park(uint32_t t, const char *s) { (void)t; (void)s; g_parked++; if (g_lent) g_ring_parked_when_lent++; return true; }
void orb_theme_upload_progress(uint32_t d, uint32_t t) { (void)d; (void)t; }
void orb_theme_upload_unpark(void) { g_parked--; }
bool orb_theme_upload_park_after_card(uint32_t t, const char *s, bool took) { if (took) g_kept_park_took++; return orb_theme_upload_park(t, s); }
void orb_theme_upload_unpark_after(const char *s, uint32_t ms)
{
    (void)ms; g_parked--;
    if (s) { g_fail_frames++; snprintf(g_last_hold_word, sizeof g_last_hold_word, "%s", s); }
    else g_staged_holds++;
}
void orb_tls_mem_psram_begin(void) {}
void orb_tls_mem_psram_end(void) {}
"""

# One case per stdin line:
#   <lan|site> <window|push> <image> <chunk,chunk,...> <want_ver|-> <want_sha|-> <running> <opts>
# opts: "-" or a comma list of knob=yes|no|busy and cut=N (the client dies after N bytes:
# abort, no finish — h_ota_body's dead-recv path). The chunk list repeats to the end.
STAGE_DRIVER_C = r"""
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "orb_ota_stage.h"
#include "orb_confirm.h"
#include "esp_app_desc.h"
#include "mbedtls/sha256.h"
extern uint8_t g_slot[];
extern int g_open_handles, g_boot_set, g_asks, g_parked, g_erases;
extern char g_mark[];
extern int g_set_boot_fail, g_frozen_on_psram;
extern __thread int g_psram_stack;
extern orb_confirm_t g_knob;
extern esp_app_desc_t g_desc;
extern size_t g_ring_lend, g_wr_max, g_wr_calls;
extern int g_lent, g_lends, g_ring_parked_when_lent, g_wr_off_grid, g_mon, g_mon_busy, g_ask_lent, g_ring_nested;
extern int g_ota1;
extern int g_kept_park_took, g_fail_frames, g_staged_holds;
extern char g_last_hold_word[48];
extern char g_ota1_line[400];

/* "LINE": the formatter alone, on fixed numbers, whole and cut. */
static void line_case(void)
{
    const orb_ota_stage_stats_t st = { .site = true, .res = "staged", .status = 200, .bytes = 2900000,
        .ms = 41000, .body_ms = 29000, .erase_ms = 6100, .write_ms = 9000, .write_max_ms = 12,
        .int_start = 24576, .int_low = 9001, .int_low_seen = 9500, .largest_min = 7400, .ring = 18640,
        .frames = 5, .card = 200 };
    char b[400], c[16];
    const int n = orb_ota_stage_line(b, sizeof b, &st);
    const int k = orb_ota_stage_line(c, sizeof c, &st);
    printf("LINE\t%d\t%s\t%d\t%s\t%d\n", n, b, k, c, orb_ota_stage_line(b, sizeof b, NULL));
}

/* D53: the take-back, driven. Line:
 *   unstage <none|stage|open> <image> <want_ver> <want_sha> <opts>
 * opts: "-" or setfail (esp_ota_set_boot_partition back to the running image fails),
 * psram (call it from a thread standing where a PSRAM-stack task stands: the flash-op
 * shims record the cache-freeze the real IDF asserts on). "stage" runs a whole good
 * SITE stage first; "open" feeds half a body and never finishes. */
static void unstage_case(char *line)
{
    char how[8], path[512], wv[40], ws[80], op[32];
    if (sscanf(line, "unstage %7s %511s %39s %79s %31s", how, path, wv, ws, op) != 5) {
        printf("BADLINE\n");
        return;
    }
    FILE *f = fopen(path, "rb");
    if (!f) { printf("NOFILE\n"); return; }
    static unsigned char img[1 << 17];
    const size_t clen = fread(img, 1, sizeof img, f);
    fclose(f);
    g_knob = ORB_CONFIRM_YES;
    g_ring_lend = 18640; g_mon_busy = 0; g_ring_nested = 0;
    g_lends = 0; g_ring_parked_when_lent = 0; g_ask_lent = 0; g_wr_max = 0; g_wr_calls = 0;
    g_wr_off_grid = 0; g_ota1 = 0; g_ota1_line[0] = '\0';
    g_boot_set = 0; g_asks = 0; g_erases = 0; g_set_boot_fail = 0; g_mark[0] = '\0';
    g_frozen_on_psram = 0; g_psram_stack = 0;
    memset(g_slot, 0xA5, 64 * 1024);
    snprintf(g_desc.version, sizeof g_desc.version, "%s", "v1.0.0");
    for (char *t = strtok(op, ","); t; t = strtok(NULL, ",")) {
        if (!strcmp(t, "setfail")) g_set_boot_fail = 1;
        else if (!strcmp(t, "psram")) g_psram_stack = 1;
    }
    orb_ota_stage_t *s = NULL;
    if (!strcmp(how, "stage") || !strcmp(how, "open")) {
        if (orb_ota_stage_begin(&s, (int)clen, ORB_OTA_SITE, wv, ws) == ESP_OK) {
            for (size_t got = 0; got < clen; ) {
                size_t n = clen - got < 1024 ? clen - got : 1024;
                if (!strcmp(how, "open")) { if (n > clen / 2) n = clen / 2; }
                orb_ota_stage_feed(s, img + got, n);
                got += n;
                if (!strcmp(how, "open")) break;      /* half a body, no finish: a stage open */
            }
            if (!strcmp(how, "stage") && !orb_ota_stage_answered(s)) orb_ota_stage_finish(s);
        }
    }
    const int rc = orb_ota_stage_unstage();
    const int busy_now = (int)orb_ota_stage_busy();     /* before the release, if a stage is open */
    char mk[16];
    snprintf(mk, sizeof mk, "%s", g_mark[0] ? g_mark : "-");   /* the take-back's own mark, before
                                                                  the release marks its answer */
    g_psram_stack = 0;
    if (s) orb_ota_stage_abort(s);
    printf("UNS\t%d\t%d\t%02x\t%d\t%s\t%d\t%d\n", rc, g_boot_set, g_slot[0], g_erases,
           mk, g_frozen_on_psram, busy_now);
}

static void hex32(const unsigned char *d, char *o) { for (int i = 0; i < 32; i++) sprintf(o + 2 * i, "%02x", d[i]); }

int main(void)
{
    char line[1024];
    setvbuf(stdout, NULL, _IOLBF, 0);
    while (fgets(line, sizeof line, stdin)) {
        if (!strncmp(line, "LINE", 4)) { line_case(); continue; }
        if (!strncmp(line, "unstage", 7)) { unstage_case(line); continue; }
        char pol[8], mode[8], path[512], chunks[256], wv[40], ws[80], run[32], opts[64];
        if (sscanf(line, "%7s %7s %511s %255s %39s %79s %31s %63s", pol, mode, path, chunks, wv, ws, run, opts) != 8) {
            printf("BADLINE\n");
            continue;
        }
        FILE *f = fopen(path, "rb");
        if (!f) { printf("NOFILE\n"); continue; }
        static unsigned char img[1 << 17];
        const size_t clen = fread(img, 1, sizeof img, f);
        fclose(f);
        size_t ch[64]; int nch = 0;
        for (char *t = strtok(chunks, ","); t && nch < 64; t = strtok(NULL, ",")) ch[nch++] = (size_t)strtoul(t, NULL, 10);
        long cut = -1;
        g_knob = ORB_CONFIRM_YES;
        g_ring_lend = 18640; g_mon_busy = 0; g_ring_nested = 0;
        g_lends = 0; g_ring_parked_when_lent = 0; g_ask_lent = 0; g_wr_max = 0; g_wr_calls = 0; g_wr_off_grid = 0;
        g_ota1 = 0; g_ota1_line[0] = '\0';
        g_kept_park_took = 0; g_fail_frames = 0; g_staged_holds = 0; g_last_hold_word[0] = '\0';
        for (char *t = strtok(opts, ","); t; t = strtok(NULL, ",")) {
            if (!strncmp(t, "cut=", 4)) cut = atol(t + 4);
            else if (!strcmp(t, "ring=0")) g_ring_lend = 0;
            else if (!strcmp(t, "ring=nested")) g_ring_nested = 1;
            else if (!strcmp(t, "mon=busy")) g_mon_busy = 1;
            else if (!strcmp(t, "knob=no")) g_knob = ORB_CONFIRM_NO;
            else if (!strcmp(t, "knob=busy")) g_knob = ORB_CONFIRM_BUSY;
        }
        snprintf(g_desc.version, sizeof g_desc.version, "%s", run);
        g_boot_set = 0; g_asks = 0; g_erases = 0; g_mark[0] = '\0';
        memset(g_slot, 0xA5, 64 * 1024);          /* not erased, not the image: a stale slot */

        orb_ota_stage_t *s = NULL;
        const orb_ota_policy_t p = !strcmp(pol, "site") ? ORB_OTA_SITE : ORB_OTA_LAN;
        const esp_err_t be = orb_ota_stage_begin(&s, (int)clen, p, strcmp(wv, "-") ? wv : NULL,
                                                 strcmp(ws, "-") ? ws : NULL);
        int fe = 0x7fff;
        bool died = false;
        if (be == ESP_OK) {
            size_t got = 0; int ci = 0;
            while (got < clen) {
                size_t n = ch[ci++ % nch];
                if (n > clen - got) n = clen - got;
                if (cut >= 0 && got + n > (size_t)cut) { died = true; break; }
                if (!strcmp(mode, "window")) {
                    char *dst = NULL; size_t room = 0;
                    orb_ota_stage_write_window(s, &dst, &room);
                    if (!dst || room == 0 || orb_ota_stage_answered(s)) break;
                    if (n > room) n = room;
                    memcpy(dst, img + got, n);
                    orb_ota_stage_feed(s, dst, n);
                } else {
                    static unsigned char mine[1 << 17];    /* the sink's own buffer, never the stager's */
                    memcpy(mine, img + got, n);
                    orb_ota_stage_feed(s, mine, n);
                    memset(mine, 0x5A, n);                 /* a caller reuses its buffer at once */
                }
                if (orb_ota_stage_answered(s)) break;
                got += n;
            }
            if (!died) fe = orb_ota_stage_finish(s);
        }
        const char *st = s ? orb_ota_stage_http_status(s) : NULL;
        const char *js = s ? orb_ota_stage_json(s) : NULL;
        const char *why = s ? orb_ota_stage_why(s) : NULL;
        char stb[64], jsb[512], whyb[128];
        snprintf(stb, sizeof stb, "%s", st ? st : "-");
        snprintf(jsb, sizeof jsb, "%s", js ? js : "-");
        snprintf(whyb, sizeof whyb, "%s", why ? why : "-");
        if (s) orb_ota_stage_abort(s);             /* the release every caller ends with */
        if (s) orb_ota_stage_abort(s);             /* and it is idempotent: a second one changes nothing */
        unsigned char d[32]; char hx[65];
        mbedtls_sha256(g_slot, clen, d, 0);
        hex32(d, hx);
        printf("RES\t%d\t%d\t%s\t%s\t%s\t%s\t%d\t%d\t%02x\t%d\t%d\t%d\t%d\t%d\t%d\t%d\t%u\t%d\t%d\t%d\t%s\t%s\t%d\t%d\t%d\t%s\n",
               be, fe, stb, jsb, whyb, hx,
               g_boot_set, (int)orb_ota_stage_busy(), g_slot[0], g_open_handles, g_asks, g_parked,
               g_ota1, g_lent, g_lends, g_ring_parked_when_lent, (unsigned)g_wr_max, g_wr_off_grid, g_mon,
               g_ask_lent, g_ota1_line[0] ? g_ota1_line : "-", g_mark[0] ? g_mark : "-",
               g_kept_park_took, g_fail_frames, g_staged_holds, g_last_hold_word[0] ? g_last_hold_word : "-");
    }
    return 0;
}
"""

SLOT_SIZE = 64 * 1024


def make_image(version, size, signed=True, magic=0xE9, seed=1):
    """A byte image the stager's readers see as an app image: the header magic at 0,
    the descriptor magic at 32, the version at 48, a deterministic body, and the
    scripted signature trailer last."""
    import random
    rnd = random.Random(seed * 7919 + size)
    b = bytearray(rnd.getrandbits(8) for _ in range(size))
    b[0] = magic
    b[32:36] = (0xABCD5432).to_bytes(4, "little")
    v = version.encode()
    b[48:80] = v + b"\0" * (32 - len(v))
    b[-16:] = b"ORB-TEST-SIGNED!" if signed else b"NOT-SIGNED-AT-AL"
    return bytes(b)


def build_stage_driver(d, stager_src=None):
    """Write the shims + a verbatim copy of the stager into d and compile the driver.
    Returns the executable path, or None (and a FAIL) when it does not build."""
    for rel, txt in STAGE_SHIMS.items():
        p = os.path.join(d, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").write(txt)
    open(os.path.join(d, "orb_ota_stage.c"), "w").write(stager_src if stager_src is not None else read(STAGER))
    open(os.path.join(d, "platform.c"), "w").write(STAGE_PLATFORM_C)
    open(os.path.join(d, "driver.c"), "w").write(STAGE_DRIVER_C)
    exe = os.path.join(d, "stage_driver")
    cmd = ["gcc", "-std=gnu11", "-O1", "-g", "-Wall", "-Wextra", "-Werror", "-fsanitize=undefined",
           "-fno-sanitize-recover=all",
           # the verbatim hexd[16] table is a deliberate non-string (gcc 15 names it)
           "-Wno-unterminated-string-initialization", "-include", os.path.join(d, "stage_prelude.h"),
           "-I", d, "-I", os.path.join(ROOT, "main", "net"), "-I", os.path.join(ROOT, "main", "sign"),
           "-o", exe, os.path.join(d, "orb_ota_stage.c"), os.path.join(d, "platform.c"),
           os.path.join(d, "driver.c"), POLICY, VERSION]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        say(False, "the stager does not build in the host driver:\n" + r.stderr[-3000:])
        return None
    return exe


def run_stage_cases(exe, lines):
    """Feed every case to one driver process; one parsed row per case."""
    r = subprocess.run([exe], input="".join(l + "\n" for l in lines), capture_output=True, text=True)
    rows = []
    for out in r.stdout.splitlines():
        f = out.split("\t")
        if f[0] == "LINE" and len(f) == 6:
            rows.append(dict(line_n=int(f[1]), line=f[2], cut_n=int(f[3]), cut=f[4], null_n=int(f[5])))
            continue
        if f[0] == "UNS" and len(f) == 8:
            rows.append(dict(rc=int(f[1]), boot=f[2] == "1", head=f[3], erases=int(f[4]),
                             mark=f[5], frozen=int(f[6]), busy=f[7] == "1", slot="", body="",
                             ota1_line=""))
            continue
        if f[0] != "RES" or len(f) != 27:
            rows.append(None)
            continue
        rows.append(dict(begin=int(f[1]), finish=int(f[2]), status=f[3], body=f[4], why=f[5], slot=f[6],
                         boot=f[7] == "1", busy=f[8] == "1", head=f[9], handles=int(f[10]),
                         asks=int(f[11]), parked=int(f[12]), ota1=int(f[13]), lent=int(f[14]),
                         lends=int(f[15]), park_lent=int(f[16]), wr_max=int(f[17]), off_grid=int(f[18]),
                         mon=int(f[19]), ask_lent=int(f[20]), ota1_line=f[21], mark=f[22],
                         kept_took=int(f[23]), fail_frames=int(f[24]), staged_holds=int(f[25]),
                         hold_word=f[26]))
    while len(rows) < len(lines):
        rows.append(None)
    if r.returncode:
        say(False, "the stage driver died (rc %d): %s" % (r.returncode, r.stderr[-300:]))
    return rows


CHUNKINGS = ("1", "7", "1000", "1024", "4096", "4097", "1024,1024,1000,1024", "1,7,4096,4097", "100000")
SIZES = (96, 3000, 4096, 4097, 20001, 40000)


def ota1_fields(line):
    """The OTA1 line as a dict, or {} when it is not one."""
    if not line.startswith("OTA1 "):
        return {}
    return dict(kv.split("=", 1) for kv in line[5:].split(" ") if "=" in kv)


def memory_ok(row, pol, size, ring="18640", lent_for_park=True):
    """docs/bench/ota-memory.md, as the stager must do it on every staged image: the ring lent
    before the park and back by the release, every flash write one page or less on the page
    grid, and exactly one OTA1 line that names what happened."""
    f = ota1_fields(row["ota1_line"])
    return (row["ota1"] == 1 and row["lent"] == 0 and row["mon"] == 0
            and (row["lends"] == 1 and row["park_lent"] == 1) == lent_for_park
            and 0 < row["wr_max"] <= 256 and row["off_grid"] == 0
            and f.get("src") == pol and f.get("res") == "staged" and f.get("status") == "200"
            and f.get("bytes") == str(size) and f.get("ring") == ring and f.get("int_low") == "4321"
            and f.get("int_start") == "20000" and int(f.get("largest_min", "0")) == 10000
            and int(f.get("erase_ms", "-1")) >= 0 and int(f.get("bps", "-1")) >= 0)


def line_checks(exe):
    """The formatter alone: every field, in order, cut cleanly, and NULL refused."""
    rows = run_stage_cases(exe, ["LINE"])
    r = rows[0] if rows else None
    want = ("OTA1 src=site res=staged status=200 bytes=2900000 ms=41000 body_ms=29000 bps=100000 "
            "erase_ms=6100 write_ms=9000 write_max_ms=12 int_start=24576 int_low=9001 "
            "int_low_seen=9500 largest_min=7400 ring=18640 frames=5 card=200 fps_x10=50")
    say(r is not None and r.get("line") == want and r.get("line_n") == len(want),
        "OTA1: the line carries every field in order (src res status bytes ms body_ms bps erase_ms "
        "write_ms write_max_ms int_start int_low int_low_seen largest_min ring frames card fps_x10)%s"
        % ("" if r and r.get("line") == want else "  (got %r)" % (r and r.get("line"))))
    say(r is not None and r.get("cut") == want[:15] and r.get("cut_n") == 15 and r.get("null_n") == -1,
        "OTA1: a short buffer is cut and terminated, a NULL stats is refused")


def drive_checks(stager_src=None, quiet=False):
    import hashlib
    with tempfile.TemporaryDirectory() as d:
        exe = build_stage_driver(d, stager_src)
        if not exe:
            return
        cases, want = [], []
        for size in SIZES:
            img = make_image("v1.1.0", size, seed=size)
            path = os.path.join(d, "img%d.bin" % size)
            open(path, "wb").write(img)
            sha = hashlib.sha256(img).hexdigest()
            for pol in ("lan", "site"):
                for mode in ("window", "push"):
                    for chunks in CHUNKINGS:
                        wv, ws = ("v1.1.0", sha) if pol == "site" else ("-", "-")
                        cases.append("%s %s %s %s %s %s v1.0.0 -" % (pol, mode, path, chunks, wv, ws))
                        want.append((pol, mode, size, chunks, sha))
        line_checks(exe)
        rows = run_stage_cases(exe, cases)
        bad = {}
        for (pol, mode, size, chunks, sha), row in zip(want, rows):
            ok = (row is not None and row["begin"] == 0 and row["finish"] == 0
                  and row["status"] == "200 OK" and '"state":"staged"' in row["body"]
                  and '"bytes":%d' % size in row["body"] and row["slot"] == sha and row["boot"]
                  and not row["busy"] and row["handles"] == 0 and row["parked"] == 0 and row["why"] == "-"
                  and memory_ok(row, pol, size))
            if not ok:
                bad.setdefault((pol, mode), []).append((size, chunks, row and (row["status"], row["finish"],
                                                                                row["slot"] == sha, row["body"][:60])))
        for pol in ("lan", "site"):
            for mode in ("window", "push"):
                b = bad.get((pol, mode), [])
                say(not b, "%s/%s: a good image reaches 200 staged, the slot holds exactly its bytes and is "
                           "committed, the door is released, for every size %s x chunking %s%s"
                    % (pol.upper(), mode, "/".join(map(str, SIZES)), "|".join(CHUNKINGS),
                       "" if not b else "  (%d bad, first %r)" % (len(b), b[0])))

        # the refusals still refuse, after any byte or none, and release everything
        g = make_image("v1.1.0", 20001, seed=3)
        gp = os.path.join(d, "good.bin"); open(gp, "wb").write(g)
        gsha = hashlib.sha256(g).hexdigest()
        u = make_image("v1.1.0", 20001, signed=False, seed=3)
        up = os.path.join(d, "unsigned.bin"); open(up, "wb").write(u)
        usha = hashlib.sha256(u).hexdigest()
        o = make_image("v0.9.0", 20001, seed=4)
        op = os.path.join(d, "older.bin"); open(op, "wb").write(o)
        osha = hashlib.sha256(o).hexdigest()
        junk = os.path.join(d, "junk.bin"); open(junk, "wb").write(b"\x00" * 20001)
        neg = [
            ("site: a hash that is not the image's -> 400 damaged, nothing committed",
             "site push %s 1000 v1.1.0 %s v1.0.0 -" % (gp, "0" * 64),
             lambda r: r["status"] == "400 Bad Request" and r["why"] == "the download is damaged"
             and not r["boot"] and r["head"] == "ff"),
            ("site: the version offered is not the image's -> 409 not offered",
             "site push %s 4097 v1.2.0 %s v1.0.0 -" % (gp, gsha),
             lambda r: r["status"] == "409 Conflict" and r["why"] == "the image is not the version offered"
             and not r["boot"]),
            ("site: an older image is refused at the gate, before any erase",
             "site push %s 1000 v0.9.0 %s v1.0.0 -" % (op, osha),
             lambda r: r["status"] == "409 Conflict" and r["why"] == "not newer than the running firmware"
             and r["head"] == "a5" and r["asks"] == 0),
            ("site: an unsigned image -> 403 unsigned, the first sector erased",
             "site window %s 1024 v1.1.0 %s v1.0.0 -" % (up, usha),
             lambda r: r["status"] == "403 Forbidden" and r["why"] == "not signed by a release key this orb trusts"
             and not r["boot"] and r["head"] == "ff"),
            ("lan: an unsigned image -> 403 signature, nothing committed",
             "lan push %s 7 - - v1.0.0 -" % up,
             lambda r: r["status"] == "403 Forbidden" and '"error":"signature"' in r["body"] and not r["boot"]),
            ("lan: an older image asks the knob; NO refuses before any erase",
             "lan push %s 1000 - - v1.0.0 knob=no" % op,
             lambda r: r["status"] == "409 Conflict" and "downgrade_not_confirmed" in r["body"]
             and r["asks"] == 1 and r["head"] == "a5"),
            ("lan: an older image the knob allows stages",
             "lan push %s 1000 - - v1.0.0 knob=yes" % op,
             lambda r: r["status"] == "200 OK" and r["asks"] == 1 and r["boot"] and r["slot"] == osha),
            ("lan: the identical stamp is refused 409 same_version",
             "lan window %s 4096 - - v1.1.0 -" % gp,
             lambda r: r["status"] == "409 Conflict" and "same_version" in r["body"] and r["head"] == "a5"),
            ("lan: not an image -> 400 not_an_image, nothing erased",
             "lan push %s 4097 - - v1.0.0 -" % junk,
             lambda r: r["status"] == "400 Bad Request" and "not_an_image" in r["body"] and r["head"] == "a5"),
            ("a body cut short of its length -> 400 aborted, nothing committed",
             "lan push %s 1000 - - v1.0.0 cut=9000" % gp,
             lambda r: r["status"] == "-" and not r["boot"] and r["head"] == "ff"),
            ("site: a body cut short -> no commit, first sector erased",
             "site window %s 4096 v1.1.0 %s v1.0.0 cut=12288" % (gp, gsha),
             lambda r: not r["boot"] and r["head"] == "ff"),
            ("a short body before the head fills -> finish answers 400 aborted",
             "lan push %s 1000 - - v1.0.0 cut=3000" % gp,
             lambda r: not r["boot"] and r["head"] == "a5"),
            ("and after every one of these, a good image still stages (the door was released)",
             "site push %s 4097 v1.1.0 %s v1.0.0 -" % (gp, gsha),
             lambda r: r["status"] == "200 OK" and r["boot"] and r["slot"] == gsha),
        ]
        # docs/bench/ota-memory.md: the ring loan, the page writes and the OTA1 line on the edges
        tiny = os.path.join(d, "tiny.bin"); open(tiny, "wb").write(b"\xE9" * 50)
        mem = [
            ("memory: SITE lends the ring from the claim, so a refusal at its gate (no park) still lent and "
             "returned it, and says res=refused status=409 bytes=0",
             "site push %s 1000 v0.9.0 %s v1.0.0 -" % (op, osha),
             lambda r: r["lends"] == 1 and r["park_lent"] == 0 and r["ota1"] == 1
             and ota1_fields(r["ota1_line"]).get("res") == "refused"
             and ota1_fields(r["ota1_line"]).get("status") == "409"
             and ota1_fields(r["ota1_line"]).get("bytes") == "0"),
            ("memory: a body cut mid-write returns the loan at the release and says res=aborted",
             "site window %s 4096 v1.1.0 %s v1.0.0 cut=12288" % (gp, gsha),
             lambda r: r["lends"] == 1 and r["lent"] == 0 and r["ota1"] == 1
             and ota1_fields(r["ota1_line"]).get("res") == "aborted"
             and ota1_fields(r["ota1_line"]).get("bytes") == "12288"),
            ("memory: a signature refusal after the writes returns the loan and says res=refused status=403",
             "site window %s 1024 v1.1.0 %s v1.0.0 -" % (up, usha),
             lambda r: r["lends"] == 1 and r["lent"] == 0 and ota1_fields(r["ota1_line"]).get("status") == "403"),
            ("memory: LAN lends nothing before its gate: a downgrade's knob card is asked with the ring home",
             "lan push %s 1000 - - v1.0.0 knob=no" % op,
             lambda r: r["asks"] == 1 and r["ask_lent"] == 0 and r["lends"] == 0
             and ota1_fields(r["ota1_line"]).get("res") == "refused"),
            ("memory: a LAN downgrade the knob allows lends the ring only after the card, for the park",
             "lan push %s 1000 - - v1.0.0 knob=yes" % op,
             lambda r: r["status"] == "200 OK" and r["asks"] == 1 and r["ask_lent"] == 0 and r["lends"] == 1
             and r["park_lent"] == 1),
            ("memory: a board with no ring to lend stages the same, ring=0",
             "lan push %s 4097 - - v1.0.0 ring=0" % gp,
             lambda r: r["status"] == "200 OK" and r["slot"] == gsha and memory_ok(r, "lan", 20001, ring="0",
                                                                                   lent_for_park=False)),
            ("memory: a loan nested inside the card's (0 B, still counted) is returned all the same, ring=0",
             "site push %s 4097 v1.1.0 %s v1.0.0 ring=nested" % (gp, gsha),
             lambda r: r["status"] == "200 OK" and r["lends"] == 1 and r["lent"] == 0
             and ota1_fields(r["ota1_line"]).get("ring") == "0"),
            ("memory: the heap monitor held elsewhere: the stage still stages, int_low=-1, its monitor untouched",
             "site push %s 7 v1.1.0 %s v1.0.0 mon=busy" % (gp, gsha),
             lambda r: r["status"] == "200 OK" and r["slot"] == gsha and r["ota1"] == 1
             and ota1_fields(r["ota1_line"]).get("int_low") == "-1"),
            ("memory: a stage refused before the claim (too small) prints no OTA1 line and lends nothing",
             "lan push %s 50 - - v1.0.0 -" % tiny,
             lambda r: r["ota1"] == 0 and r["lends"] == 0 and r["lent"] == 0),
        ]
        rows = run_stage_cases(exe, [c for _, c, _ in mem])
        for (name, _, pred), row in zip(mem, rows):
            ok = row is not None and pred(row) and not row["busy"] and row["parked"] == 0 and row["lent"] == 0 \
                and row["mon"] == 0 and row["wr_max"] <= 256 and row["off_grid"] == 0
            say(ok, name + ("" if ok or quiet else "  (got %r)" % (row and {k: row[k] for k in
                                                                              ("status", "ota1", "lends", "lent", "mon", "wr_max", "ota1_line")})))

        # F5 (v1.9.16c bench): the glass during an update. A knob yes parks through the kept
        # card (its unpark goes back where the card stood, not to the menu it is drawn on);
        # every failure after the park ends on the one failure line before the dial comes
        # back; a staged LAN image keeps its full bar up for the reboot; a staged site image
        # gives the glass straight back (its restart notice is a card that needs it).
        glass = [
            ("F5: a LAN image the knob allows parks after the kept card, which had the glass",
             "lan push %s 1000 - - v1.0.0 knob=yes" % op,
             lambda r: r["status"] == "200 OK" and r["kept_took"] == 1 and r["staged_holds"] == 1
             and r["fail_frames"] == 0),
            ("F5: a staged LAN image holds its full bar for the reboot, no failure line",
             "lan push %s 4097 - - v1.0.0 -" % gp,
             lambda r: r["status"] == "200 OK" and r["staged_holds"] == 1 and r["fail_frames"] == 0
             and r["kept_took"] == 0),
            ("F5: a staged site image gives the glass straight back: no hold, no failure line",
             "site push %s 4097 v1.1.0 %s v1.0.0 -" % (gp, gsha),
             lambda r: r["status"] == "200 OK" and r["staged_holds"] == 0 and r["fail_frames"] == 0),
            ("F5: a body cut mid-write says the update failed on the glass, then the dial",
             "lan push %s 1000 - - v1.0.0 cut=9000" % gp,
             lambda r: r["fail_frames"] == 1 and r["hold_word"] == "Update failed" and r["staged_holds"] == 0),
            ("F5: a signature refusal after the writes says the update failed",
             "lan push %s 7 - - v1.0.0 -" % up,
             lambda r: r["status"] == "403 Forbidden" and r["fail_frames"] == 1
             and r["hold_word"] == "Update failed"),
            ("F5: a site hash mismatch says the update failed",
             "site push %s 1000 v1.1.0 %s v1.0.0 -" % (gp, "0" * 64),
             lambda r: r["status"] == "400 Bad Request" and r["fail_frames"] == 1),
            ("F5: a refusal before the park (the knob said no) paints nothing on the glass",
             "lan push %s 1000 - - v1.0.0 knob=no" % op,
             lambda r: r["fail_frames"] == 0 and r["staged_holds"] == 0 and r["kept_took"] == 0),
        ]
        rows = run_stage_cases(exe, [c for _, c, _ in glass])
        for (name, _, pred), row in zip(glass, rows):
            ok = row is not None and pred(row) and row["parked"] == 0 and not row["busy"] and row["lent"] == 0
            say(ok, name + ("" if ok or quiet else "  (got %r)" % (row and {k: row[k] for k in
                ("status", "parked", "kept_took", "fail_frames", "staged_holds", "hold_word")})))

        rows = run_stage_cases(exe, [c for _, c, _ in neg])
        for (name, _, pred), row in zip(neg, rows):
            ok = (row is not None and pred(row) and not row["busy"] and row["handles"] == 0 and row["parked"] == 0
                  and row["lent"] == 0 and row["ota1"] == 1 and row["mon"] == 0 and row["wr_max"] <= 256
                  and row["ask_lent"] == 0)
            say(ok, name + ("" if ok or quiet else "  (got %r)" % (row and {k: row[k] for k in
                                                                              ("status", "why", "boot", "head", "busy", "handles", "parked", "asks")})))

        # D53: taking a staged image back, driven (the knob turned during the restart notice)
        uns = [
            ("unstage: with nothing staged: ESP_OK and no flash call at all",
             "unstage none %s v1.1.0 %s -" % (gp, gsha),
             lambda r: r["rc"] == 0 and not r["boot"] and r["head"] == "a5" and r["erases"] == 0
             and r["mark"] == "-" and not r["busy"]),
            ("unstage: after a finished stage: the boot slot is the running image's again, marked unstaged",
             "unstage stage %s v1.1.0 %s -" % (gp, gsha),
             lambda r: r["rc"] == 0 and not r["boot"] and r["mark"] == "unstaged" and r["erases"] == 0
             and r["head"] == "e9" and not r["busy"]),
            ("unstage: a stage open on the ladder is refused, its slot, boot order and mark untouched, "
             "and the door still held for it",
             "unstage open %s v1.1.0 %s -" % (gp, gsha),
             lambda r: r["rc"] == 259 and not r["boot"] and r["head"] == "a5" and r["erases"] == 0
             and r["mark"] == "-" and r["busy"]),
            ("unstage: set_boot_partition failing: the staged slot's first sector erased, the bootable "
             "staged image gone, still ESP_OK and marked",
             "unstage stage %s v1.1.0 %s setfail" % (gp, gsha),
             lambda r: r["rc"] == 0 and r["erases"] >= 1 and r["head"] == "ff"
             and r["mark"] == "unstaged"),
            ("unstage: its flash calls are cache-freeze calls: made on a PSRAM-stack task they count "
             "(the studio task may only reach them through the hop)",
             "unstage stage %s v1.1.0 %s psram" % (gp, gsha),
             lambda r: r["rc"] == 0 and r["frozen"] >= 1),
        ]
        rows = run_stage_cases(exe, [c for _, c, _ in uns])
        for (name, _, pred), row in zip(uns, rows):
            ok = row is not None and pred(row)
            say(ok, name + ("" if ok or quiet else "  (got %r)" % (row,)))
        # the take-back's first sector guard, on the same bytes a refusal erases
        rows = run_stage_cases(exe, ["site push %s 4097 v1.1.0 %s v1.0.0 -" % (gp, gsha),
                                     "unstage stage %s v1.1.0 %s setfail" % (gp, gsha),
                                     "site push %s 4097 v1.1.0 %s v1.0.0 -" % (gp, gsha)])
        say(len(rows) == 3 and rows[0] and rows[0]["boot"] and rows[1] and rows[1]["rc"] == 0
            and rows[2] and rows[2]["boot"] and rows[2]["slot"] == gsha,
            "a staged image, taken back with the call stuck and its slot erased, stages again whole "
            "afterwards (D53: the take-back leaves the ladder and the door exactly as they were)%s"
            % ("" if len(rows) == 3 else "  (got %r)" % (rows,)))


# ---- mutations ---------------------------------------------------------------------

def _all_checks(quiet=True):
    """Run the whole battery; return whether ANY check failed. During mutations the
    transient failures are the point — they are reported as the catch, not as suite
    failures, so the list stays exactly what the un-mutated run would have shown."""
    before = len(FAILS)
    table_checks()
    sentence_checks()
    stager_shape_checks()
    caller_checks()
    cmake_checks()
    drive_checks(quiet=True)
    caught = len(FAILS) > before
    if quiet and caught:
        del FAILS[before:]
    return caught


def mutate_all():
    """Each mutant breaks one promise; every one must be caught."""
    stager, net, words, policy, cmake = (read(p) for p in (STAGER, NET, WORDS, POLICY, CMAKE))

    def restore():
        for p, t in ((STAGER, stager), (NET, net), (WORDS, words), (POLICY, policy), (CMAKE, cmake)):
            open(p, "w").write(t)

    def sub1(path, text, a, b):
        if a not in text:                    # a stale pattern would be a mutant that mutates nothing
            raise SystemExit("mutation pattern not found in %s: %r" % (os.path.basename(path), a[:60]))
        open(path, "w").write(text.replace(a, b, 1))

    mutants = [
        ("policy: the site door sends an unprovable order to the knob",
         lambda: sub1(POLICY, policy, "return ORB_OTA_REFUSE_NOT_NEWER;", "return ORB_OTA_ASK_KNOB;")),
        ("policy: the LAN door refuses what the knob decides",
         lambda: sub1(POLICY, policy, "return ORB_OTA_ASK_KNOB;", "return ORB_OTA_REFUSE_SAME;")),
        ("stager: the damaged sentence reworded",
         lambda: sub1(STAGER, stager, '"the download is damaged"', '"the download looks damaged"')),
        ("words.en.json: the unsigned sentence reworded",
         lambda: sub1(WORDS, words, '"not signed by a release key this orb trusts"',
                      '"not signed by a trusted release key"')),
        ("stager: site_pair_ok waves any 64 bytes through as the sha",
         lambda: sub1(STAGER, stager,
                      "        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f')))",
                      "        if (0)")),
        ("stager: the knob call moves ahead of the policy",
         lambda: sub1(STAGER, stager, "orb_ota_policy_decide", "orb_ota_policy_decide_unused")),
        ("orb_net.c: the caller grows a confirm of its own",
         lambda: sub1(NET, net, "    orb_ota_stage_finish(s);",
                      "    orb_confirm_ask(\"x\", \"y\", 0);\n    orb_ota_stage_finish(s);")),
        ("orb_net.c: the want-version header stops being read",
         lambda: sub1(NET, net, 'httpd_req_get_hdr_value_len(req, "X-Orb-Want-Version")',
                      'httpd_req_get_hdr_value_len(req, "X-Orb-Wont-Version")')),
        ("stager (F1): finish refuses the unanswered stage every good upload is",
         lambda: sub1(STAGER, stager, "    if (!s)\n        return ESP_ERR_INVALID_ARG;\n    if (s->status ||",
                      "    if (!s || !s->status)\n        return ESP_ERR_INVALID_ARG;\n    if (s->status ||")),
        ("stager (F3): the rest of the chunk that filled the head is dropped",
         lambda: sub1(STAGER, stager, "        if (s->state != ST_WRITING || take == n)\n            return ESP_OK;",
                      "        return ESP_OK;")),
        ("stager: abort keeps a half-written, uncommitted slot",
         lambda: sub1(STAGER, stager, "if (s->wrote && !s->committed && s->target)", "if (0)")),
        ("stager: the glass is unparked twice (finish, then the release)",
         lambda: sub1(STAGER, stager, "    orb_theme_upload_unpark();\n    s->parked = false;\n    st_ring_return(s);",
                      "    orb_theme_upload_unpark();\n    st_ring_return(s);")),
        ("stager (ota-memory): the ring is never lent",
         lambda: sub1(STAGER, stager, "    s->ring_was = display_dma_borrow_counted(&s->ring_held);",
                      "    s->ring_was = 0;")),
        ("stager (ota-memory): the return is paired on the bytes, so a nested loan is kept",
         lambda: sub1(STAGER, stager, "    if (!s->ring_held)\n        return;\n    s->ring_held = false;",
                      "    if (!s->ring_was)\n        return;\n    s->ring_held = false;")),
        ("stager (ota-memory): SITE waits for the park to lend the ring",
         lambda: sub1(STAGER, stager, "    if (p == ORB_OTA_SITE)\n        st_ring_lend(s);",
                      "    if (0)\n        st_ring_lend(s);")),
        ("stager (ota-memory): LAN lends from the claim too, and the knob card is asked with the ring away",
         lambda: sub1(STAGER, stager, "    if (p == ORB_OTA_SITE)\n        st_ring_lend(s);",
                      "    if (1)\n        st_ring_lend(s);")),
        ("stager (ota-memory): the release keeps the loan of a stage cut mid-write",
         lambda: sub1(STAGER, stager, "    st_ring_return(s);            /* after the unpark, and on every path",
                      "    (void)0;            /* after the unpark, and on every path")),
        ("stager (ota-memory): the writes go to the flash whole, straight from the caller's PSRAM chunk",
         lambda: sub1(STAGER, stager, "        size_t k = OTA_PAGE - (s->wr_off % OTA_PAGE);", "        size_t k = n;")),
        ("stager (ota-memory): the pages are cut off the slot's grid",
         lambda: sub1(STAGER, stager, "        size_t k = OTA_PAGE - (s->wr_off % OTA_PAGE);", "        size_t k = OTA_PAGE;")),
        ("stager (ota-memory): OTA1 is never printed",
         lambda: sub1(STAGER, stager, "    st_stats_close(s, was_answered);", "    (void)was_answered;")),
        ("stager (ota-memory): a second release prints OTA1 again",
         lambda: sub1(STAGER, stager, "    s->t0_us = 0;\n    EXT_RAM_BSS_ATTR static char line[320];",
                      "    EXT_RAM_BSS_ATTR static char line[320];")),
        ("stager (ota-memory): the heap monitor is left running after the stage",
         lambda: sub1(STAGER, stager, "        (void)heap_caps_monitor_local_minimum_free_size_stop();\n        s->mon = false;\n    }\n    s->t0_us = 0;\n    EXT_RAM",
                      "        s->mon = false;\n    }\n    s->t0_us = 0;\n    EXT_RAM")),
        ("stager (ota-memory): a cut body is called refused",
         lambda: sub1(STAGER, stager, 'was_answered ? "refused" : "aborted"', '"refused"')),
        ("stager: a site offer's hash is never compared",
         lambda: sub1(STAGER, stager, "return memcmp(hex, s->want_sha, 65) == 0;", "return hex[0] != 1;")),
        ("stager (D53): unstage leaves the boot partition where the stage put it",
         lambda: sub1(STAGER, stager, "    const esp_err_t e = esp_ota_set_boot_partition(run);",
                      "    (void)run; const esp_err_t e = ESP_OK;")),
        ("stager (D53): a failing set_boot_partition leaves the staged slot bootable",
         lambda: sub1(STAGER, stager, "        (void)esp_partition_erase_range(boot, 0, 4096);",
                      "        ;")),
        ("stager (D53): unstage takes back a stage that is still open",
         lambda: sub1(STAGER, stager,
                      "    if (s_ota_busy)                       /* a stage is open on the ladder: "
                      "not ours to take back */",
                      "    if (0)                       /* a stage is open on the ladder: not ours "
                      "to take back */")),
        ("stager (D53): nothing staged still pays a flash call",
         lambda: sub1(STAGER, stager, "    if (boot == run)\n        return ESP_OK;",
                      "    if (0)\n        return ESP_OK;")),
        ("CMakeLists: the stager is left out of the build",
         lambda: sub1(CMAKE, cmake, '        "net/orb_ota_stage.c"', '#       "net/orb_ota_stage.c"')),
    ]
    for name, break_it in mutants:
        break_it()
        try:
            caught = _all_checks()
        finally:
            restore()
        say(caught, "mutant caught: %s" % name)


def main():
    table_checks()
    sentence_checks()
    stager_shape_checks()
    caller_checks()
    cmake_checks()
    drive_checks()
    if MUTATE:
        print()
        mutate_all()
    print()
    if FAILS:
        print("host_ota_stage_test: %d FAILED" % len(FAILS))
        return 1
    print("host_ota_stage_test: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
