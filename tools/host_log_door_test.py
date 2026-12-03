#!/usr/bin/env python3
"""tools/host_log_door_test.py — /api/v1/log keeps the downgrade history and the last
restart above the ring's tail (bench F8 item 2, and the item 1/3 readouts).

What F8 saw: after a reboot /api/v1/log no longer had the downgrade line; only the NVS
copy printed at boot (orb_sigstore_print_downlog) survived, on the console. The print
goes into the 2 KB log ring like every boot line and the door shows the newest 1 KB, so
the boot ladder rolls it out within seconds. The door now reads the kept history from
NVS on every request (orb_sigstore_downlog_text) and sends it, the last restart's line
(orb_restart_last) and a "# net:" readout as header lines.

This compiles the SHIPPING code on host gcc under ASan/UBSan: the downgrade-log half of
main/sign/orb_sigstore.c (everything above its developer-mode section, verbatim) over an
in-memory NVS, the real log ring main/util/orb_log.c (its esp_log_set_vprintf hook fed by
the harness's ESP_LOG shim, as the device's logger feeds it), and h_log with its header
helper lifted out of main/net/orb_net.c beside httpd shims that record the chunks.

  1 survives-the-ring     two downgrades written through orb_sigstore_downlog, then 8 KB
                          of log lines: the door still shows both, newest first, in the
                          boot print's words, above a tail that no longer has them
  2 four-kept             five downgrades: the four newest, the oldest gone
  3 no-history            no namespace, then a garbage blob: no NVS header line, and the
                          door still answers (ring header, tail, terminating chunk)
  4 restart-line          orb_restart_last() non-empty -> "# <line>" in the header
  5 boot-print-words      orb_sigstore_print_downlog's lines (through the ring) are the
                          door's lines without their "# "
  6 net-readout           the "# net:" line names the open sessions and the heap
  7 small-cap             downlog_text into a 60 B heap block: whole lines only, never
                          past the block (ASan), always terminated

--mutations: the NVS read skipped (1), newest-first reversed (1), the cap check removed
(7: ASan). --root DIR: the pre-fix tree (i6-merge) fails case 1.

Run:  python3 tools/host_log_door_test.py [--mutations] [--root DIR]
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


SHIMS = {
    "esp_err.h": r"""#pragma once
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_FAIL -1
#define ESP_ERR_NO_MEM 0x101
#define ESP_ERR_INVALID_ARG 0x102
#define ESP_ERR_NOT_FOUND 0x105
#define ESP_ERR_NVS_NOT_FOUND 0x1102
#define ESP_ERR_NVS_INVALID_LENGTH 0x110c
static inline const char *esp_err_to_name(esp_err_t e) { (void)e; return "ESP_ERR"; }
""",
    "esp_log.h": r"""#pragma once
#include <stdarg.h>
#include "esp_err.h"
typedef int (*vprintf_like_t)(const char *, va_list);
vprintf_like_t esp_log_set_vprintf(vprintf_like_t f);
void host_log(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
#define ESP_LOGI(t, fmt, ...) host_log("I (1) %s: " fmt "\n", t, ##__VA_ARGS__)
#define ESP_LOGW(t, fmt, ...) host_log("W (1) %s: " fmt "\n", t, ##__VA_ARGS__)
#define ESP_LOGE(t, fmt, ...) host_log("E (1) %s: " fmt "\n", t, ##__VA_ARGS__)
""",
    "esp_timer.h": r"""#pragma once
#include <stdint.h>
extern int64_t g_now_us;
static inline int64_t esp_timer_get_time(void) { return g_now_us; }
""",
    os.path.join("freertos", "FreeRTOS.h"): r"""#pragma once
typedef int portMUX_TYPE;
#define portMUX_INITIALIZER_UNLOCKED 0
#define portENTER_CRITICAL(m) ((void)(m))
#define portEXIT_CRITICAL(m) ((void)(m))
""",
    "nvs.h": r"""#pragma once
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"
typedef uint32_t nvs_handle_t;
typedef enum { NVS_READONLY, NVS_READWRITE } nvs_open_mode_t;
esp_err_t nvs_open_from_partition(const char *part, const char *ns, nvs_open_mode_t m, nvs_handle_t *h);
esp_err_t nvs_get_blob(nvs_handle_t h, const char *key, void *out, size_t *len);
esp_err_t nvs_set_blob(nvs_handle_t h, const char *key, const void *v, size_t len);
esp_err_t nvs_commit(nvs_handle_t h);
void nvs_close(nvs_handle_t h);
""",
    "nvs_flash.h": r"""#pragma once
#include "esp_err.h"
esp_err_t nvs_flash_init_partition(const char *label);
""",
    "esp_http_server.h": r"""#pragma once
#include <stddef.h>
#include <sys/types.h>
#include "esp_err.h"
typedef void *httpd_handle_t;
typedef struct { httpd_handle_t handle; } httpd_req_t;
esp_err_t httpd_resp_set_type(httpd_req_t *r, const char *type);
esp_err_t httpd_resp_send_chunk(httpd_req_t *r, const char *buf, ssize_t len);
esp_err_t httpd_get_client_list(httpd_handle_t hd, size_t *fds, int *client_fds);
""",
}

HARNESS_PRE = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "esp_err.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "esp_http_server.h"
#include "nvs.h"
#include "nvs_flash.h"
#include "orb_log.h"
#include "orb_sigstore.h"
#define EXT_RAM_BSS_ATTR
#define MALLOC_CAP_INTERNAL 1u
#define TAG "orb_net"

int64_t g_now_us;
static vprintf_like_t g_sink;
vprintf_like_t esp_log_set_vprintf(vprintf_like_t f) { vprintf_like_t o = g_sink; g_sink = f; return o; }
void host_log(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    if (g_sink) g_sink(fmt, ap);
    va_end(ap);
}

/* ---- in-memory NVS: one blob key in one namespace is all this half uses ---- */
static bool   g_part_ok = true, g_ns_exists;
static uint8_t g_blob[1024];
static size_t g_blob_len;
static bool   g_blob_set;
esp_err_t nvs_flash_init_partition(const char *l) { (void)l; return g_part_ok ? ESP_OK : ESP_FAIL; }
esp_err_t nvs_open_from_partition(const char *p, const char *ns, nvs_open_mode_t m, nvs_handle_t *h)
{
    (void)p; (void)ns;
    if (!g_ns_exists && m == NVS_READONLY) return ESP_ERR_NVS_NOT_FOUND;
    g_ns_exists = true;
    *h = 1;
    return ESP_OK;
}
esp_err_t nvs_get_blob(nvs_handle_t h, const char *k, void *out, size_t *len)
{
    (void)h; (void)k;
    if (!g_blob_set) return ESP_ERR_NVS_NOT_FOUND;
    if (*len < g_blob_len) return ESP_ERR_NVS_INVALID_LENGTH;
    memcpy(out, g_blob, g_blob_len);
    *len = g_blob_len;
    return ESP_OK;
}
esp_err_t nvs_set_blob(nvs_handle_t h, const char *k, const void *v, size_t len)
{
    (void)h; (void)k;
    if (len > sizeof g_blob) return ESP_FAIL;
    memcpy(g_blob, v, len); g_blob_len = len; g_blob_set = true;
    return ESP_OK;
}
esp_err_t nvs_commit(nvs_handle_t h) { (void)h; return ESP_OK; }
void nvs_close(nvs_handle_t h) { (void)h; }

/* ---- httpd: the reply as one string ---- */
static char   g_body[16384];
static size_t g_body_n;
static bool   g_body_done;
esp_err_t httpd_resp_set_type(httpd_req_t *r, const char *t) { (void)r; (void)t; return ESP_OK; }
esp_err_t httpd_resp_send_chunk(httpd_req_t *r, const char *buf, ssize_t len)
{
    (void)r;
    if (!buf) { g_body_done = true; return ESP_OK; }
    if (len < 0) len = (ssize_t)strlen(buf);
    if (g_body_n + (size_t)len >= sizeof g_body) return ESP_FAIL;
    memcpy(g_body + g_body_n, buf, (size_t)len);
    g_body_n += (size_t)len;
    g_body[g_body_n] = '\0';
    return ESP_OK;
}
esp_err_t httpd_get_client_list(httpd_handle_t hd, size_t *fds, int *cf)
{
    (void)hd;
    if (*fds < 2) return ESP_ERR_INVALID_ARG;
    cf[0] = 54; cf[1] = 55; *fds = 2;
    return ESP_OK;
}
static size_t heap_caps_get_free_size(unsigned c) { (void)c; return 12345; }
static size_t heap_caps_get_largest_free_block(unsigned c) { (void)c; return 7168; }
static size_t heap_caps_get_minimum_free_size(unsigned c) { (void)c; return 311; }
static int64_t orb_sd_lock_held_ms(void) { return 0; }
/* F13: the longest hold since the last read, as orb_sd.c keeps it (scripted: the Bronze
 * ask's 58 s by the install worker). */
static uint32_t orb_sd_lock_max_take(char *who, size_t whosz)
{
    snprintf(who, whosz, "%s", "orb_jobs");
    return 58238;
}
static char g_last[160];
static const char *orb_restart_last(void) { return g_last; }
"""

HARNESS_POST = r"""
static int fails;
static void check(const char *name, bool ok)
{
    printf("%s %s\n", ok ? "PASS" : "FAIL", name);
    if (!ok) { fails++; printf("---- body ----\n%.1500s\n--------------\n", g_body); }
}
static void door(void)
{
    g_body[0] = '\0'; g_body_n = 0; g_body_done = false;
    httpd_req_t req = { .handle = (httpd_handle_t)0x1 };
    (void)h_log(&req);
}
static void flood(int bytes)
{
    for (int i = 0; i * 64 < bytes; i++)
        ESP_LOGI("clock", "clock 6 fps | flush frames 6 avg 140 ms | line %04d", i);
}
static void reset_nvs(void) { g_ns_exists = false; g_blob_set = false; g_blob_len = 0; g_part_ok = true; }

int main(void)
{
    orb_log_init();

    /* 1 */
    reset_nvs();
    g_now_us = 10LL * 1000000;
    orb_sigstore_downlog("firmware", "v1.8.5+6687c47", "v1.8.4+a7bdb7f");
    g_now_us = 20LL * 1000000;
    orb_sigstore_downlog("app", "clock v1.8.2", "clock v1.8.1");
    flood(8192);
    door();
    const char *want1 =
        "# kept in NVS (orb.sig/downlog), newest first:\n"
        "# downgrade #1 (up +20s): app clock v1.8.2 -> clock v1.8.1\n"
        "# downgrade #2 (up +10s): firmware v1.8.5+6687c47 -> v1.8.4+a7bdb7f\n";
    check("1 survives-the-ring", strstr(g_body, want1) != NULL &&
          strstr(g_body, "downgrade allowed") == NULL && g_body_done);

    /* 5: the boot print's words, through the ring, against the door's */
    flood(4096);
    orb_sigstore_print_downlog();
    char tail[2048];
    orb_log_tail(tail, sizeof tail);
    check("5 boot-print-words",
          strstr(tail, "sigstore: downgrade #1 (up +20s): app clock v1.8.2 -> clock v1.8.1\n") &&
          strstr(tail, "sigstore: downgrade #2 (up +10s): firmware v1.8.5+6687c47 -> v1.8.4+a7bdb7f\n") &&
          strstr(g_body, "# downgrade #1 (up +20s): app clock v1.8.2 -> clock v1.8.1\n"));

    /* 6 */
    check("6 net-readout", strstr(g_body, "# net: 2 session(s) open (peak ") != NULL &&
          strstr(g_body, "internal 12345 B free, largest 7168 B, min 311 B") != NULL &&
          strstr(g_body, "card lock longest hold 58238 ms (orb_jobs) since the last read\n") != NULL);

    /* 2 */
    reset_nvs();
    for (int i = 1; i <= 5; i++) {
        char f[24], t[24];
        snprintf(f, sizeof f, "v1.%d.1", i); snprintf(t, sizeof t, "v1.%d.0", i);
        g_now_us = (int64_t)i * 1000000;
        orb_sigstore_downlog("firmware", f, t);
    }
    door();
    char *net2 = strstr(g_body, "# net: ");     /* the header ends at the net line */
    if (net2) *net2 = '\0';
    check("2 four-kept", strstr(g_body, "# downgrade #1 (up +5s): firmware v1.5.1 -> v1.5.0\n") &&
          strstr(g_body, "# downgrade #4 (up +2s): firmware v1.2.1 -> v1.2.0\n") &&
          !strstr(g_body, "v1.1.1") && !strstr(g_body, "# downgrade #5"));
    if (net2) *net2 = '#';

    /* 3 */
    reset_nvs();
    door();
    bool ok3 = !strstr(g_body, "# kept in NVS") && strstr(g_body, "# log ring: ") && g_body_done;
    g_ns_exists = true; g_blob_set = true; g_blob_len = 322;
    memset(g_blob, 0xA5, sizeof g_blob);
    door();
    ok3 = ok3 && !strstr(g_body, "# kept in NVS") && !strstr(g_body, "# downgrade") && g_body_done;
    g_part_ok = false;
    door();
    ok3 = ok3 && !strstr(g_body, "# kept in NVS") && g_body_done;
    check("3 no-history", ok3);

    /* 4 */
    reset_nvs();
    snprintf(g_last, sizeof g_last, "last restart: display stall heal: menu (noted at +19.000 s, reset sw)");
    door();
    check("4 restart-line",
          strstr(g_body, "\n# last restart: display stall heal: menu (noted at +19.000 s, reset sw)\n") != NULL);
    g_last[0] = '\0';

#ifdef HAVE_DOWNLOG_TEXT
    /* 7 */
    reset_nvs();
    g_now_us = 3LL * 1000000;
    orb_sigstore_downlog("firmware", "v1.8.5+6687c47", "v1.8.4+a7bdb7f");
    g_now_us = 4LL * 1000000;
    orb_sigstore_downlog("app", "clock v1.8.2+8da806e", "clock v1.8.1+be3bd1c");
    char *small = malloc(60);
    const size_t n7 = orb_sigstore_downlog_text(small, 60);
    const bool ok7 = n7 < 60 && strlen(small) == n7 && (n7 == 0 || small[n7 - 1] == '\n');
    char *tiny = malloc(1);
    const size_t n7b = orb_sigstore_downlog_text(tiny, 1);
    check("7 small-cap", ok7 && n7b == 0 && tiny[0] == '\0');
    free(small); free(tiny);
#else
    printf("FAIL 7 small-cap (no orb_sigstore_downlog_text in this tree)\n");
    fails++;
#endif
    /* 8: F9 (v1.9.16c bench) — a same-release rebuild the knob allowed is named as one, live,
     * at the boot print and on the door; a real downgrade and an unplaceable stamp keep theirs. */
    reset_nvs();
    g_now_us = 30LL * 1000000;
    orb_sigstore_downlog("firmware", "v1.9.16+11cfd01", "v1.9.16+c7e2df0");
    char live8[2048];
    orb_log_tail(live8, sizeof live8);
    g_now_us = 31LL * 1000000;
    orb_sigstore_downlog("firmware", "v1.9.16+c7e2df0", "v1.9.15+0a1b2c3");
    g_now_us = 32LL * 1000000;
    orb_sigstore_downlog("firmware", "v1.9.16+c7e2df0", "nightly");
    door();
    flood(4096);
    orb_sigstore_print_downlog();
    char tail8[2048];
    orb_log_tail(tail8, sizeof tail8);
    check("8 same-release-words",
          strstr(live8, "sigstore: same-release rebuild allowed: firmware v1.9.16+11cfd01 -> v1.9.16+c7e2df0") &&
          !strstr(live8, "downgrade allowed: firmware v1.9.16+11cfd01") &&
          strstr(g_body, "# unprovable install #1 (up +32s): firmware v1.9.16+c7e2df0 -> nightly\n") &&
          strstr(g_body, "# downgrade #2 (up +31s): firmware v1.9.16+c7e2df0 -> v1.9.15+0a1b2c3\n") &&
          strstr(g_body, "# same-release rebuild #3 (up +30s): firmware v1.9.16+11cfd01 -> v1.9.16+c7e2df0\n") &&
          strstr(tail8, "sigstore: same-release rebuild #3 (up +30s): firmware v1.9.16+11cfd01 -> v1.9.16+c7e2df0\n"));

    printf("DONE fails=%d\n", fails);
    return fails ? 1 : 0;
}
"""


def lift_net(net_c):
    out = []
    m = re.search(r"^#define NET_HTTPD_MAX_SOCKETS .*$", net_c, re.M)
    if m:
        out.append(m.group(0) + NL)
    for m in re.finditer(r"^static (?:volatile )?u?int(?:8|32|64)_t\s+s_(?:sess_\w+|send_stalls);.*$", net_c, re.M):
        out.append(m.group(0) + NL)
    if "static size_t log_door_head(" in net_c:
        out.append(brace_fn(net_c, "static size_t log_door_head(") + NL)
    out.append(brace_fn(net_c, "static esp_err_t h_log(httpd_req_t *req)") + NL)
    return "".join(out)


def lift_sig(sig_c):
    cut = sig_c.find("/* ── Developer mode and the legacy list")
    if cut < 0:
        raise SystemExit("lift: orb_sigstore.c's developer-mode marker moved")
    return sig_c[:cut]


MUTANTS = {
    "nvs-read-skipped": ("const esp_err_t e = nvs_get_blob(h, SIG_NVS_KEY, blob, &len);",
                         "const esp_err_t e = ESP_ERR_NVS_NOT_FOUND; (void)len;", "FAIL 1 "),
    "oldest-first": ("const size_t n = dl_parse(blob, len, ents, DL_MAX);  /* junk reads as none */",
                     "const size_t n = dl_parse(blob, len, ents, DL_MAX);  /* junk reads as none */\n"
                     "    for (size_t a = 0, b = n ? n - 1 : 0; a < b; a++, b--) "
                     "{ dl_ent_t t = ents[a]; ents[a] = ents[b]; ents[b] = t; }", "FAIL 1 "),
    "no-cap-check": ("if (w < 0 || (size_t)w >= cap - o) {", "if (w < 0) {", "7"),
}


def build_run(root, work, sig_text, net_text, tag):
    w = tempfile.mkdtemp(dir=work)
    shim = os.path.join(w, "shim")
    for rel, txt in SHIMS.items():
        p = os.path.join(shim, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").write(txt)
    open(os.path.join(w, "sig.c"), "w").write(sig_text)
    have = "orb_sigstore_downlog_text(" in sig_text
    open(os.path.join(w, "door.c"), "w").write(HARNESS_PRE + net_text + HARNESS_POST)
    exe = os.path.join(w, "door")
    cmd = ["gcc", "-std=gnu11", "-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
           "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-Wno-unused-variable",
           "-Wno-unused-parameter", "-DCONFIG_ORB_USB_MTP=0"] + (["-DHAVE_DOWNLOG_TEXT"] if have else []) + [
           "-I", shim, "-I", os.path.join(root, "main", "util"), "-I", os.path.join(root, "main", "sign"),
           "-o", exe, os.path.join(w, "door.c"), os.path.join(w, "sig.c"),
           os.path.join(root, "main", "util", "orb_log.c")] + (
           [os.path.join(root, "main", "sign", "orb_version.c")] if '"orb_version.h"' in sig_text else [])
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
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
    sig = lift_sig(open(os.path.join(root, "main", "sign", "orb_sigstore.c"), encoding="utf-8").read())
    net = lift_net(open(os.path.join(root, "main", "net", "orb_net.c"), encoding="utf-8").read())
    failed = []
    with tempfile.TemporaryDirectory(prefix="logdoor-") as work:
        print("== battery ==")
        rc, out = build_run(root, work, sig, net, "battery")
        sys.stdout.write(out)
        if rc or "DONE fails=0" not in out:
            failed.append("battery")
        if do_mut:
            for name, (old, new, red) in MUTANTS.items():
                if sig.count(old) != 1:
                    print("mutant %-18s anchor found %d times" % (name, sig.count(old)))
                    failed.append("mutant:" + name)
                    continue
                rc, out = build_run(root, work, sig.replace(old, new), net, name)
                if red == "7":
                    # ASan, or glibc's fortify check where the host compiler turns it on by default
                    caught = rc != 0 and ("Sanitizer" in out or "FAIL 7" in out
                                          or "buffer overflow detected" in out)
                else:
                    caught = red in out
                print("mutant %-18s %s" % (name, "CAUGHT" if caught else "SURVIVED"))
                if not caught:
                    failed.append("mutant:" + name)
    print("host_log_door_test: %s" % ("green" if not failed else "FAILURES: " + ", ".join(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
