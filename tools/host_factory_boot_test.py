#!/usr/bin/env python3
"""host_factory_boot_test.py — F20: the boot that applies a deferred factory reset still
starts Wi-Fi, and says which door asked for it.

Bronze (integration-7, A24): Orb Manager's Reset, confirmed on the knob, rebooted into a
setup boot that drew the join code and started no radio:

    W orb_net: deferred factory reset: serial RESET ALL was acked last boot; erasing now
    W wifi:wifi osi_nvs_open fail ret=4367
    E orb_net: esp_wifi_init: ESP_ERR_NVS_PART_NOT_FOUND

The serial RESET ALL did the same on integration-6 (console-10-reset.log). Both doors set
an RTC intent and reboot; app_main runs nvs_flash_init(), then the deferred wipe, whose
nvs_flash_erase() DEINITIALISES the default partition before erasing it (IDF
nvs_api.cpp: "if the partition is initialized, uninitialize it first"). Nothing mounted it
again, so esp_wifi_init's nvs_open of "nvs.net80211" met no partition. The wipe now hands
the default partition back initialised, and each door writes its own intent word.

This lifts the REAL reset_intent_door, reset_default_nvs_reinit, net_factory_reset,
reset_apply_task, orb_net_apply_pending_factory_reset and net_reset_confirmed out of
main/net/orb_net.c (dying by name if they move), and compiles them against an NVS fake
with IDF's semantics (an erase deinitialises a mounted partition; nvs_open on an
unmounted one is ESP_ERR_NVS_PART_NOT_FOUND). Each case plays app_main's order —
nvs_flash_init(), the apply, then esp_wifi_init's nvs_open("nvs.net80211"):

  1 no-intent             nothing erased, nothing logged, Wi-Fi opens
  2 garbage-intent        a cold power-on's random RTC word wipes nothing
  3 knob-reset            net_reset_confirmed's word: storage + default erased, the name
                          reseeded, the log names the knob (not "serial"), and Wi-Fi
                          OPENS its namespace afterwards (the F20 failure)
  4 serial-reset          the serial word: same wipe, log says "serial RESET ALL"
  5 one-shot              the boot after an applied reset erases nothing
  6 partial-wipe          storage will not erase: the boot reports it AND still mounts
                          the default partition for Wi-Fi
  7 unmountable-default   the re-mount meets NO_FREE_PAGES: main.c's recovery (erase,
                          init) runs and Wi-Fi opens
  8 main-order (lint)     app_main calls nvs_flash_init(), then the apply, then the setup
                          boot / orb_net_start
  9 serial-door (lint)    the serial RESET verb writes RESET_ALL_INTENT_MAGIC

--mutations plants: no-reinit (the pre-fix erase path), knob-writes-serial-word (the
pre-fix wording), apply-before-init (main.c order) — each must turn the run red.

Run:  python3 tools/host_factory_boot_test.py [--root DIR] [--mutations]
"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


def lift(text, pattern, where):
    m = re.search(pattern, text)
    if not m:
        sys.exit("could not lift %r from %s — did the code move? (a pre-F20 tree has no "
                 "reset_intent_door / reset_default_nvs_reinit: that is the finding)"
                 % (pattern[:60], where))
    return m.group(0)


def func(name, ret="static esp_err_t"):
    return r"%s\s*%s\([^)]*\)\n\{[\s\S]*?\n\}" % (re.escape(ret).replace(r"\ ", r"\s+"), name)


HAR_PRE = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_FAIL -1
#define ESP_ERR_NO_MEM 0x101
#define ESP_ERR_TIMEOUT 0x107
#define ESP_ERR_NVS_BASE 0x1100
#define ESP_ERR_NVS_NO_FREE_PAGES (ESP_ERR_NVS_BASE + 0x0d)
#define ESP_ERR_NVS_PART_NOT_FOUND (ESP_ERR_NVS_BASE + 0x0f)
#define ESP_ERR_NVS_NEW_VERSION_FOUND (ESP_ERR_NVS_BASE + 0x10)
#define RTC_NOINIT_ATTR
static const char *esp_err_to_name(esp_err_t e)
{
    switch (e) {
    case ESP_OK: return "ESP_OK";
    case ESP_FAIL: return "ESP_FAIL";
    case ESP_ERR_NVS_NO_FREE_PAGES: return "ESP_ERR_NVS_NO_FREE_PAGES";
    case ESP_ERR_NVS_PART_NOT_FOUND: return "ESP_ERR_NVS_PART_NOT_FOUND";
    default: return "ESP_ERR_?";
    }
}
static char g_log[8192];
static int g_log_n;
#define LOGP(l, t, ...) do { int _k = snprintf(g_log + g_log_n, sizeof g_log - (size_t)g_log_n, \
    l " %s: ", t); if (_k > 0) g_log_n += _k; _k = snprintf(g_log + g_log_n, \
    sizeof g_log - (size_t)g_log_n, __VA_ARGS__); if (_k > 0) g_log_n += _k; \
    if (g_log_n < (int)sizeof g_log - 1) { g_log[g_log_n++] = '\n'; } g_log[g_log_n] = '\0'; } while (0)
#define ESP_LOGI(t, ...) LOGP("I", t, __VA_ARGS__)
#define ESP_LOGW(t, ...) LOGP("W", t, __VA_ARGS__)
#define ESP_LOGE(t, ...) LOGP("E", t, __VA_ARGS__)

/* ---- the NVS fake: IDF's mount semantics, two partitions ---- */
typedef uint32_t nvs_handle_t;
typedef enum { NVS_READONLY, NVS_READWRITE } nvs_open_mode_t;
struct part { const char *name; bool mounted; bool erased_once; int erase_fail; int init_fail;
              char name_key[32]; };
static struct part g_parts[2] = { { .name = "nvs" }, { .name = "storage" } };
static struct part *P(const char *n)
{
    for (int i = 0; i < 2; i++) if (!strcmp(g_parts[i].name, n)) return &g_parts[i];
    fprintf(stderr, "unknown partition %s\n", n); abort();
}
static esp_err_t nvs_flash_init_partition(const char *n)
{
    struct part *p = P(n);
    if (p->init_fail) { p->init_fail--; return ESP_ERR_NVS_NO_FREE_PAGES; }
    p->mounted = true;
    return ESP_OK;
}
static esp_err_t nvs_flash_init(void) { return nvs_flash_init_partition("nvs"); }
static esp_err_t nvs_flash_erase_partition(const char *n)
{
    struct part *p = P(n);
    p->mounted = false;                   /* IDF: a mounted partition is deinitialised first */
    if (p->erase_fail) return ESP_FAIL;
    p->erased_once = true;
    p->name_key[0] = '\0';
    return ESP_OK;
}
static esp_err_t nvs_flash_erase(void) { return nvs_flash_erase_partition("nvs"); }
static struct part *g_open[8];
static esp_err_t nvs_open_from_partition(const char *n, const char *ns, nvs_open_mode_t m,
                                         nvs_handle_t *h)
{
    (void)ns; (void)m;
    struct part *p = P(n);
    if (!p->mounted) return ESP_ERR_NVS_PART_NOT_FOUND;
    for (uint32_t i = 1; i < 8; i++) if (!g_open[i]) { g_open[i] = p; *h = i; return ESP_OK; }
    return ESP_FAIL;
}
static esp_err_t nvs_open(const char *ns, nvs_open_mode_t m, nvs_handle_t *h)
{
    return nvs_open_from_partition("nvs", ns, m, h);
}
static esp_err_t nvs_set_str(nvs_handle_t h, const char *k, const char *v)
{
    if (h < 1 || h > 7 || !g_open[h]) return ESP_FAIL;
    if (!strcmp(k, "name")) snprintf(g_open[h]->name_key, sizeof g_open[h]->name_key, "%s", v);
    return ESP_OK;
}
static esp_err_t nvs_commit(nvs_handle_t h) { return (h >= 1 && h <= 7 && g_open[h]) ? ESP_OK : ESP_FAIL; }
static void nvs_close(nvs_handle_t h) { if (h >= 1 && h <= 7) g_open[h] = NULL; }

/* ---- FreeRTOS, run inline: the eraser task runs to completion on create ---- */
typedef int BaseType_t;
typedef int *SemaphoreHandle_t;
#define pdPASS 1
#define pdTRUE 1
#define pdMS_TO_TICKS(x) (x)
static int g_sem_given, g_sem_obj;
static SemaphoreHandle_t xSemaphoreCreateBinary(void) { g_sem_given = 0; return &g_sem_obj; }
static void xSemaphoreGive(SemaphoreHandle_t s) { (void)s; g_sem_given = 1; }
static BaseType_t xSemaphoreTake(SemaphoreHandle_t s, int t) { (void)s; (void)t; return g_sem_given; }
static void vSemaphoreDelete(SemaphoreHandle_t s) { (void)s; }
static void vTaskDelete(void *t) { (void)t; }
static BaseType_t xTaskCreate(void (*fn)(void *), const char *n, int st, void *a, int pr, void *h)
{
    (void)n; (void)st; (void)pr; (void)h; fn(a); return pdPASS;
}

/* ---- the timer door net_reset_confirmed uses, and the rest of orb_net.c it touches ---- */
typedef void *esp_timer_handle_t;
typedef struct { void (*callback)(void *); } esp_timer_create_args_t;
static int g_timer;
static esp_err_t esp_timer_create(const esp_timer_create_args_t *a, esp_timer_handle_t *t)
{ (void)a; *t = &g_timer; return ESP_OK; }
static esp_err_t esp_timer_start_once(esp_timer_handle_t t, uint64_t us) { (void)t; (void)us; return ESP_OK; }
static void esp_restart(void) { }
static void orb_restart_note(const char *w) { (void)w; }
static void orb_svc_note_clean_reboot(void) { }
static void factory_restart_cb(void *a) { (void)a; }
/* v1.9.16c F14: the reset tells the site first; an unlinked boot like this one has nobody to tell */
#define NET_RESET_CARD_MS 2000
#define NET_RESET_TELL_MS 3000
static int64_t s_reset_deadline_us;
static esp_timer_handle_t s_reset_timer;
static int64_t esp_timer_get_time(void) { return 0; }
static bool orb_studio_reset_tell(void) { return false; }
static const char *TAG = "orb_net";
#define NET_NVS_PARTITION "storage"
#define NET_NVS_NAMESPACE "orb.net"
#define NET_NAME_KEY "name"
#define NET_NAME_DEFAULT "The Orb"
static int g_pend_clears, g_auth_clears;
static void pend_clear(void) { g_pend_clears++; }
static void gate_auth_clear_locked(void) { g_auth_clears++; }
static nvs_handle_t s_nvs;
static bool s_joining;
static volatile bool s_prov_recovery_session;
static char s_name[33], s_tz[64], s_mode[16];
esp_err_t orb_net_apply_pending_factory_reset(void);

/* ---- v1.9.16 (owner, bench 27): what else a reset takes — the apps partition, the theme
 * pool and the card. Each fake records the one call it answers. ---- */
#define ESP_ERR_NOT_FOUND 0x105
typedef struct { const char *label; uint32_t size; } esp_partition_t;
#define ESP_PARTITION_TYPE_DATA 1
#define ESP_PARTITION_SUBTYPE_ANY 0xff
static esp_partition_t g_apps_part = { "apps", 0xD0000 };
static int g_apps_erased, g_pool_wipes, g_card_asks, g_apps_missing;
static uint32_t g_apps_erase_len;
static const esp_partition_t *esp_partition_find_first(int t, int st, const char *label)
{
    (void)t; (void)st;
    return (!g_apps_missing && label && !strcmp(label, "apps")) ? &g_apps_part : NULL;
}
static esp_err_t esp_partition_erase_range(const esp_partition_t *p, uint32_t off, uint32_t n)
{
    if (p == &g_apps_part && off == 0) { g_apps_erased++; g_apps_erase_len = n; }
    return ESP_OK;
}
static void orb_theme_wipe_pool_this_boot(void) { g_pool_wipes++; }
static esp_err_t orb_sdw_request(bool from_reset) { if (from_reset) g_card_asks++; return ESP_OK; }
"""

HAR_POST = r"""
static int fails;
static void check(const char *name, bool ok)
{
    printf("%s %s%s%s\n", ok ? "PASS" : "FAIL", name, ok ? "" : " :: log=\n", ok ? "" : g_log);
    if (!ok) fails++;
}
/* one boot, app_main's order: mount the default partition, apply, then esp_wifi_init */
static esp_err_t g_wifi;
static void boot(uint32_t rtc_word)
{
    g_log[0] = '\0'; g_log_n = 0;
    for (int i = 0; i < 2; i++) { g_parts[i].mounted = false; g_parts[i].erased_once = false; }
    snprintf(g_parts[1].name_key, sizeof g_parts[1].name_key, "Kitchen");
    if (nvs_flash_init() != ESP_OK) { nvs_flash_erase(); nvs_flash_init(); }
    s_reset_all_intent = rtc_word;
    (void)orb_net_apply_pending_factory_reset();
    nvs_handle_t h = 0;
    g_wifi = nvs_open("nvs.net80211", NVS_READWRITE, &h);   /* wifi osi_nvs_open */
    if (g_wifi == ESP_OK) nvs_close(h);
}
static bool has(const char *s) { return strstr(g_log, s) != NULL; }
int main(void)
{
    boot(0);
    check("case1 no-intent wifi", g_wifi == ESP_OK && !g_parts[0].erased_once && !g_parts[1].erased_once
          && g_log_n == 0);
    check("case1 no-intent: no app, theme or card is touched", !g_apps_erased && !g_pool_wipes && !g_card_asks);
    boot(0xdeadbeefu);
    check("case2 garbage-intent wipes nothing", g_wifi == ESP_OK && !g_parts[1].erased_once);

    s_reset_all_intent = 0;
    net_reset_confirmed();                          /* the knob, on the boot before */
    const uint32_t knob_word = s_reset_all_intent;
    boot(knob_word);
    check("case3 knob erases both", g_parts[0].erased_once && g_parts[1].erased_once && g_auth_clears == 1);
    check("case3 knob reseeds the name", !strcmp(g_parts[1].name_key, "The Orb"));
    check("case3 knob names its door", has("confirmed on the knob was acked last boot") && !has("serial"));
    check("case3 knob: wifi opens its namespace (F20)", g_wifi == ESP_OK);
    check("case3 knob: the installed apps go, the whole partition (bench 27)",
          g_apps_erased == 1 && g_apps_erase_len == 0xD0000);
    check("case3 knob: the theme pool is emptied at its start this boot", g_pool_wipes == 1);
    check("case3 knob: the SD card erase is asked for", g_card_asks == 1);
    check("case3 knob: and each says so in the log",
          has("installed apps erased") && has("stored themes go") && has("SD card is erased later this boot"));

    boot(RESET_ALL_INTENT_MAGIC);
    check("case4 serial names its door", has("serial RESET ALL was acked last boot"));
    check("case4 serial: wifi opens its namespace", g_wifi == ESP_OK && g_parts[1].erased_once);

    boot(s_reset_all_intent);                       /* whatever the apply left in RTC */
    check("case5 one-shot", !g_parts[1].erased_once && g_wifi == ESP_OK);

    g_parts[1].erase_fail = 1;
    boot(RESET_ALL_INTENT_MAGIC);
    g_parts[1].erase_fail = 0;
    check("case6 partial wipe reported", has("incomplete"));
    check("case6 a wipe that did not complete leaves the apps, themes and card (it did not reseed)",
          g_apps_erased == 2 && g_pool_wipes == 2 && g_card_asks == 2);
    check("case6 partial wipe: wifi still opens", g_wifi == ESP_OK);

    /* the re-mount after the erase meets NO_FREE_PAGES once: the boot-top mount is the
     * first init, so let that pass and fail the one after the erase */
    g_parts[0].init_fail = 0;
    g_log[0] = '\0'; g_log_n = 0;
    for (int i = 0; i < 2; i++) { g_parts[i].mounted = false; g_parts[i].erased_once = false; }
    nvs_flash_init();
    g_parts[0].init_fail = 1;
    s_reset_all_intent = knob_word;
    (void)orb_net_apply_pending_factory_reset();
    nvs_handle_t h = 0;
    g_wifi = nvs_open("nvs.net80211", NVS_READWRITE, &h);
    check("case7 unmountable default recovered", g_wifi == ESP_OK);
    return fails ? 1 : 0;
}
"""


def build_and_run(net_c, work):
    parts = [
        lift(net_c, r"#define RESET_ALL_INTENT_MAGIC [^\n]*", "orb_net.c"),
        lift(net_c, r"#define RESET_KNOB_INTENT_MAGIC [^\n]*", "orb_net.c"),
        lift(net_c, r"RTC_NOINIT_ATTR static uint32_t s_reset_all_intent;", "orb_net.c"),
        lift(net_c, func("reset_intent_door", "static const char *"), "orb_net.c"),
        lift(net_c, func("reset_default_nvs_reinit"), "orb_net.c"),
        lift(net_c, func("net_factory_reset"), "orb_net.c"),
        lift(net_c, func("reset_wipe_owned", "static void"), "orb_net.c"),
        lift(net_c, r"static esp_err_t s_reset_apply_rc;\nstatic SemaphoreHandle_t s_reset_apply_done;",
             "orb_net.c"),
        lift(net_c, func("reset_apply_task", "static void"), "orb_net.c"),
        lift(net_c, func("orb_net_apply_pending_factory_reset", "esp_err_t"), "orb_net.c"),
        lift(net_c, func("net_reset_confirmed", "static void"), "orb_net.c"),
    ]
    src = HAR_PRE + "\n".join(parts) + HAR_POST
    c = os.path.join(work, "factory_boot.c")
    exe = os.path.join(work, "factory_boot")
    open(c, "w", encoding="utf-8").write(src)
    r = subprocess.run(["gcc", "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror",
                        "-Wno-unused-function", "-fsanitize=address,undefined",
                        "-fno-sanitize-recover=all", "-o", exe, c],
                       capture_output=True, text=True)
    if r.returncode:
        return 1, "build failed:\n" + r.stderr[-3000:]
    r = subprocess.run([exe], capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout + r.stderr


def main_order(main_c):
    """case8: in app_main, mount, then apply, then the setup boot and orb_net_start."""
    code = re.sub(r"/\*[\s\S]*?\*/|//[^\n]*", "", main_c)    # comments name these calls too
    i = code.find("void app_main(void)")
    body = code[i:] if i >= 0 else ""
    a = body.find("nvs_flash_init()")
    b = body.find("orb_net_apply_pending_factory_reset()")
    c = body.find("orb_net_setup_boot()")
    d = body.find("orb_net_start()")
    e = body.find("orb_sdw_boot()")      # v1.9.16: the reset's card erase runs this same boot
    # v1.9.16 bench round 2 (R11): the setup branch a factory reset boots into erases the card
    # too, before the setup screen, so the bar is on the boot that erases
    m = re.search(r"if \(orb_net_setup_boot\(\)\) \{([\s\S]*?)setup_boot\(\);", body)
    setup_erases = bool(m) and re.search(r"if \(orb_sdw_boot\(\)\) \{\s*orb_restart_note\([^;]*\);\s*esp_restart\(\);",
                                           m.group(1)) is not None
    return i >= 0 and 0 <= a < b < c and b < d and b < e and setup_erases


def serial_door(net_c):
    """case9: the serial verb arms with the serial word, the knob with its own."""
    m = re.search(r'!memcmp\(line, "RESET", 5\)\) \{[\s\S]*?esp_restart\(\);', net_c)
    return bool(m) and "s_reset_all_intent = RESET_ALL_INTENT_MAGIC;" in m.group(0)


def run(root):
    net_c = open(os.path.join(root, "main/net/orb_net.c"), encoding="utf-8").read()
    main_c = open(os.path.join(root, "main/main.c"), encoding="utf-8").read()
    return run_texts(net_c, main_c)


def run_texts(net_c, main_c):
    with tempfile.TemporaryDirectory() as work:
        rc, out = build_and_run(net_c, work)
    ok8 = main_order(main_c)
    ok9 = serial_door(net_c)
    out += "%s case8 main-order\n%s case9 serial-door\n" % ("PASS" if ok8 else "FAIL",
                                                            "PASS" if ok9 else "FAIL")
    return (rc == 0 and ok8 and ok9), out


MUTANTS = [
    ("reset-keeps-everything-it-was-given", "net", "        reset_wipe_owned();\n", "\n"),
    ("reset-keeps-the-apps", "net", "    const esp_err_t ae = ap ? esp_partition_erase_range(ap, 0, ap->size) : ESP_ERR_NOT_FOUND;",
     "    const esp_err_t ae = ESP_OK; (void)ap;"),
    ("reset-keeps-the-themes", "net", "    orb_theme_wipe_pool_this_boot();\n", "\n"),
    ("reset-keeps-the-card", "net", "    const esp_err_t se = orb_sdw_request(true);", "    const esp_err_t se = ESP_OK;"),
    ("no-reinit", "net", "    (void)reset_default_nvs_reinit();", "    /* F20 mutant */"),
    ("knob-writes-serial-word", "net",
     "s_reset_all_intent = RESET_KNOB_INTENT_MAGIC;", "s_reset_all_intent = RESET_ALL_INTENT_MAGIC;"),
    ("setup-boot-defers-the-erase", "main", "        if (orb_sdw_boot()) {", "        if (false) {"),
    ("setup-boot-keeps-the-mount", "main", "            esp_restart();\n        }\n#endif\n        setup_boot();",
     "        }\n#endif\n        setup_boot();"),
    ("apply-before-init", "main", "    esp_err_t ret = nvs_flash_init();",
     "    orb_net_apply_pending_factory_reset();\n    esp_err_t ret = nvs_flash_init();"),
]


def mutations(root):
    net_c = open(os.path.join(root, "main/net/orb_net.c"), encoding="utf-8").read()
    main_c = open(os.path.join(root, "main/main.c"), encoding="utf-8").read()
    bad = 0
    for name, which, old, new in MUTANTS:
        src = net_c if which == "net" else main_c
        if src.count(old) != 1:
            print("MUT-FAIL stale anchor: %s" % name)
            bad += 1
            continue
        src = src.replace(old, new)
        if which == "main":
            # the apply-before-init mutant leaves the real call in place too: the order
            # lint reads the FIRST call, which is now above the mount
            ok, out = run_texts(net_c, src)
        else:
            ok, out = run_texts(src, main_c)
        red = [ln for ln in out.splitlines() if ln.startswith(("FAIL", "build failed"))]
        print("%s %s%s" % ("MUT-CAUGHT" if not ok else "MUT-ESCAPED", name,
                           (" :: " + "; ".join(red)) if red else ""))
        bad += ok
    print("mutations: %d planted, %d escaped or stale" % (len(MUTANTS), bad))
    return 1 if bad else 0


def main():
    root = os.path.normpath(os.path.join(HERE, ".."))
    args = sys.argv[1:]
    if "--root" in args:
        root = args[args.index("--root") + 1]
    if "--mutations" in args:
        ok, out = run(root)
        if not ok:
            print(out, end="")
            sys.exit("the unmutated tree is red; mutations mean nothing until it passes")
        return mutations(root)
    ok, out = run(root)
    print(out, end="")
    print("host_factory_boot_test: %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
