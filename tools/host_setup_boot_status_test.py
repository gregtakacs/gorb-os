#!/usr/bin/env python3
"""/api/v1/status in a setup boot (integration-8 bench F22 and F23).

    python3 tools/host_setup_boot_status_test.py

F22: an unsigned GET /api/v1/status?full=1 on the setup hotspot panicked the orb every time
(LoadProhibited at 0x34: orb_bg_canvas_state -> canvas_wanted read the theme through the NULL
pointer a setup boot leaves). Checked here:
  1. canvas_wanted(), lifted verbatim from main/gfx/orb_sched.c and run against a geometry
     whose theme is NULL, answers false and does not crash; with a GIF theme it answers true.
  2. h_status forces the plain frame in a setup boot, after reading ?full and before the
     frame is chosen, so nothing else the full frame reads can be reached from the hotspot.
F23: the setup page polls the plain /api/v1/status for the erase card's word, which lived only
in the full frame. Checked here:
  3. the plain frame's format carries "sd":{"wipe":…,"wipe_card":…} with orb_sdw_result() and
     orb_sdw_card_word_now() as its last two arguments;
  4. the page's sdwPoll reads that route (no ?full) and that field.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


SCHED = read("main", "gfx", "orb_sched.c")
NET = read("main", "net", "orb_net.c")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import orb_page_words  # noqa: E402  the setup page as the build sends it (main/net/setup.html, its words in)
FAILS = []


def check(ok, what):
    print("%s  %s" % ("ok  " if ok else "FAIL", what))
    if not ok:
        FAILS.append(what)


def lift(src, sig):
    """The whole function that starts with `sig`, braces balanced."""
    i = src.find(sig)
    if i < 0:
        return None
    j = src.index("{", i)
    depth = 0
    for k in range(j, len(src)):
        if src[k] == "{":
            depth += 1
        elif src[k] == "}":
            depth -= 1
            if depth == 0:
                return src[i:k + 1]
    return None


HARNESS = r"""
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#define CLK_GIF_MAX 64
typedef struct { unsigned char pad[0x34]; int bg_mode; int gif_frames; } clk_theme_t;
typedef struct { clk_theme_t *theme; } geo_t;
static geo_t s_geo;
static geo_t *orb_theme_geo(void) { return &s_geo; }
#define clk_theme (*orb_theme_geo()->theme)
/*FN*/
int main(int argc, char **argv) {
    (void)argv;
    static clk_theme_t gif = { .bg_mode = 1, .gif_frames = 8 };
    if (argc > 1) { s_geo.theme = &gif; return canvas_wanted() ? 0 : 3; }
    s_geo.theme = NULL;
    return canvas_wanted() ? 2 : 0;
}
"""


def t_canvas_wanted():
    fn = lift(SCHED, "static bool canvas_wanted(void)")
    check(fn is not None, "canvas_wanted() is in orb_sched.c")
    if fn is None:
        return
    cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    if not cc:
        print("SKIP  canvas_wanted run (no C compiler)")
        return
    tmp = tempfile.mkdtemp()
    try:
        c = os.path.join(tmp, "h.c")
        exe = os.path.join(tmp, "h")
        open(c, "w").write(HARNESS.replace("/*FN*/", fn))
        r = subprocess.run([cc, "-std=c11", "-Wall", "-Werror", "-o", exe, c],
                           capture_output=True, text=True, timeout=60)
        check(r.returncode == 0, "canvas_wanted() compiles against the stub geometry")
        if r.returncode != 0:
            sys.stdout.write(r.stderr[-1500:])
            return
        r = subprocess.run([exe], capture_output=True, timeout=20)
        check(r.returncode == 0,
              "F22: with no theme (a setup boot) canvas_wanted() answers false without a "
              "crash (exit %d)" % r.returncode)
        r = subprocess.run([exe, "gif"], capture_output=True, timeout=20)
        check(r.returncode == 0, "with a GIF theme canvas_wanted() still answers true")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def t_status_frames():
    fn = lift(NET, "static esp_err_t h_status(httpd_req_t *req)")
    check(fn is not None, "h_status is in orb_net.c")
    if fn is None:
        return
    q = fn.find('httpd_query_key_value(q, "full"')
    g = fn.find("if (s_setup_boot) full = false;")
    pick = fn.find("if (!full) {")
    check(q >= 0 and pick >= 0, "h_status reads ?full and picks a frame")
    check(g >= 0 and q < g < pick,
          "F22: a setup boot forces the plain frame, after ?full is read and before the "
          "frame is chosen")
    if pick < 0:
        return
    end = fn.find("if (sn < 0", pick)
    plain = fn[pick:end]
    check('\\"sd\\":{\\"wipe\\":\\"%s\\",\\"wipe_card\\":\\"%s\\"}' in plain,
          'F23: the plain frame carries "sd":{"wipe":…,"wipe_card":…}')
    check('\\"question\\":%s,' in plain,
          'F24: the plain frame carries "question" (a card on the glass)')
    flat = re.sub(r"\s+", " ", plain)
    check('orb_confirm_would_busy() ? "true" : "false", orb_sdw_result()' in flat,
          "F24: question is orb_confirm_would_busy(), just before the sd words")
    check(flat.rstrip().endswith('orb_sigstore_devmode() ? "true" : "false");'),
          "dev_mode stays the plain frame's last field (host_dev_mode_test's rule)")
    check("orb_sdw_result(), orb_sdw_card_word_now()," in flat,
          "F23: the sd words are orb_sdw_result() and orb_sdw_card_word_now()")


def t_status_ssid():
    """v1.9.16c F13 (bench C8): neither page named the network the orb is on. Both frames carry
    "ssid", the escaped network of the association that holds the lease, "" without one."""
    fn = lift(NET, "static esp_err_t h_status(httpd_req_t *req)")
    if fn is None:
        check(False, "h_status is in orb_net.c")
        return
    flat = re.sub(r"\s+", " ", fn)
    check(flat.count('\\"rssi\\":%d,\\"ssid\\":\\"%s\\",') == 2,
          'F13: both frames carry "ssid" right after "rssi"')
    check(flat.count("mac_str, rssi, ssid_js, app->version") == 2,
          "F13: both frames fill it from ssid_js, in the format's order")
    m = re.search(r'char ssid_js\[2 \* NET_SSID_MAX \+ 1\] = "";\s*if \(s_sta_up\) \{\s*wifi_ap_record_t cur;\s*'
                  r'if \(esp_wifi_sta_get_ap_info\(&cur\) == ESP_OK\) \{([\s\S]*?)\n    \}', fn)
    check(m is not None, 'F13: ssid_js starts "" and is read only with a lease, from the driver')
    if m:
        b = m.group(1)
        check("raw[NET_SSID_MAX] = '\\0';" in b and
              "orb_wtry_esc(ssid_js, sizeof ssid_js, raw) == (size_t)-1) ssid_js[0] = '\\0';" in b,
              "F13: the 32-byte driver field is terminated and JSON-escaped, never half-written")
    check(0 <= fn.find("char ssid_js[") < fn.find("if (!full) {"),
          "F13: the name is read before either frame is chosen")


def t_page_reads_plain():
    m = re.search(r"async function sdwPoll\(\)\{(.*?)\nasync function ", orb_page_words.built("setup"), re.S)
    check(m is not None, "the setup page has sdwPoll")
    if not m:
        return
    body = m.group(1)
    check("j('/api/v1/status')" in body,
          "the page polls the plain /api/v1/status (never ?full=1, which a setup boot "
          "answers plain anyway)")
    check("d.sd.wipe_card" in body, "the page reads sd.wipe_card from that frame")


def main():
    t_canvas_wanted()
    t_status_frames()
    t_status_ssid()
    t_page_reads_plain()
    if FAILS:
        print("host_setup_boot_status_test: %d failed" % len(FAILS))
        return 1
    print("host_setup_boot_status_test: all passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
