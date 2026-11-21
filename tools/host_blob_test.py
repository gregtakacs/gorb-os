#!/usr/bin/env python3
"""Host bench for kept bodies off the glass (main/app/orb_app_blob.c, plan §70).

The shipped file compiles here with host gcc against stub headers (the card is a temp
directory, blobio's jobs are run by the harness through the file's own pick/run_job), and
its glass rules are held to the owner's ruling (2026-11-21: "any PSRAM an app needs while in
the background should be stashed to SD card and loaded in when the app comes to the front ...
not re-fetch the whole thing from the internet"):

- on the glass nothing moves; a few seconds off it (ORB_BLOB_SHED_S), every body in PSRAM is
  parked, and once written it holds no PSRAM, its length still answers (no re-fetch), and its
  card copy reads back byte for byte;
- past the 15-minute linger a parked body stays on the card (nothing freed);
- back on the glass before a park began, the park is called off (the body stays in PSRAM);
- a body already on the card gives its PSRAM back at once when it goes off the glass again;
- with no card, off the glass the bodies stay in PSRAM and go after the linger (the old rule);
- glass reclaim's shed answers false with no card, so the caller frees as before.

Run:  python3 tools/host_blob_test.py              (rc 0 = pass)
      python3 tools/host_blob_test.py --mutations  (proves the checks bite)
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "main", "app", "orb_app_blob.c")

MUTATIONS = [
    ("        if (b->off_since_us) unpark_pending(b);", "        ;"),
    ("    if (!b->shed && b->used && off >= (int64_t)ORB_BLOB_SHED_S * 1000000) {",
     "    if (!b->shed && b->used && off >= 0) {"),
    ("    if (b->used && off >= (int64_t)ORB_BLOB_LINGER_S * 1000000) {",
     "    if (b->used && off >= (int64_t)ORB_BLOB_LINGER_S * 1000000 && !b->shed) {"),
    ("orb_blob_park(app_slot, i) == ESP_ERR_NOT_SUPPORTED) return false;",
     "orb_blob_park(app_slot, i) == ESP_ERR_NOT_SUPPORTED) ;"),
    ("        if (e->job != J_WRITE || e->running || e->orphan || e->jgen != e->gen) continue;",
     "        if (e->job != J_WRITE || e->orphan || e->jgen != e->gen) continue;"),
    ("        b->shed = false;\n        return;", "        return;"),
]

STUBS = {
    "esp_attr.h": "#pragma once\n#define EXT_RAM_BSS_ATTR\n#define IRAM_ATTR\n",
    "esp_err.h": "#pragma once\ntypedef int esp_err_t;\n#define ESP_OK 0\n#define ESP_FAIL -1\n"
                 "#define ESP_ERR_NO_MEM 0x101\n#define ESP_ERR_INVALID_ARG 0x102\n"
                 "#define ESP_ERR_INVALID_STATE 0x103\n#define ESP_ERR_NOT_FOUND 0x105\n"
                 "#define ESP_ERR_NOT_SUPPORTED 0x106\n",
    "esp_heap_caps.h": "#pragma once\n#include <stdlib.h>\n#define MALLOC_CAP_SPIRAM 1\n#define MALLOC_CAP_8BIT 2\n"
                       "#define MALLOC_CAP_INTERNAL 4\n"
                       "static inline void *heap_caps_malloc(size_t n, int c) { (void)c; return malloc(n); }\n"
                       "static inline void *heap_caps_calloc(size_t k, size_t n, int c) { (void)c; return calloc(k, n); }\n"
                       "static inline void heap_caps_free(void *p) { free(p); }\n",
    "esp_log.h": "#pragma once\n#include <stdio.h>\n"
                 "#define ESP_LOGI(t, ...) do { (void)(t); if (0) printf(__VA_ARGS__); } while (0)\n"
                 "#define ESP_LOGW(t, ...) do { (void)(t); if (0) printf(__VA_ARGS__); } while (0)\n",
    "esp_timer.h": "#pragma once\n#include <stdint.h>\nextern int64_t fake_now_us;\n"
                   "static inline int64_t esp_timer_get_time(void) { return fake_now_us; }\n",
    "freertos/FreeRTOS.h": "#pragma once\n#include <stdint.h>\n#include <stdbool.h>\n"
                           "typedef int StaticSemaphore_t;\ntypedef int *SemaphoreHandle_t;\n"
                           "typedef int StackType_t;\ntypedef int StaticTask_t;\ntypedef void *TaskHandle_t;\n"
                           "#define portMAX_DELAY 0xffffffffu\n#define pdTRUE 1\n#define pdMS_TO_TICKS(x) (x)\n",
    "freertos/semphr.h": "#pragma once\nstatic inline SemaphoreHandle_t xSemaphoreCreateMutexStatic(StaticSemaphore_t *b) { return b; }\n"
                         "static inline int xSemaphoreTake(SemaphoreHandle_t m, uint32_t t) { (void)m; (void)t; return 1; }\n"
                         "static inline int xSemaphoreGive(SemaphoreHandle_t m) { (void)m; return 1; }\n",
    "freertos/task.h": "#pragma once\nstatic inline void xTaskNotifyGive(TaskHandle_t t) { (void)t; }\n"
                       "static inline void vTaskDelay(uint32_t t) { (void)t; }\n"
                       "static inline uint32_t ulTaskNotifyTake(int c, uint32_t t) { (void)c; (void)t; return 0; }\n"
                       "static int fake_task;\n"
                       "static inline TaskHandle_t xTaskCreateStaticPinnedToCore(void (*f)(void *), const char *n, int s,\n"
                       "    void *a, int p, StackType_t *k, StaticTask_t *b, int c)\n"
                       "{ (void)f; (void)n; (void)s; (void)a; (void)p; (void)k; (void)b; (void)c; return &fake_task; }\n",
    "orb_app.h": "#pragma once\n#define ORB_APP_CAP 4\n",
    "orb_glass.h": "#pragma once\n#include <stdlib.h>\nextern int glass_live;\n"
                   "static inline void *orb_glass_alloc_only(size_t n) { glass_live++; return malloc(n); }\n"
                   "static inline void orb_glass_free(void *p) { if (p) { glass_live--; free(p); } }\n",
    "orb_jobs.h": "#pragma once\nstatic inline bool orb_jobs_busy(void) { return false; }\n",
    "orb_sd.h": "#pragma once\n#include <stdbool.h>\n#include <stdint.h>\nextern bool fake_card;\n"
                "static inline bool orb_sd_mounted(void) { return fake_card; }\n"
                "static inline bool orb_sd_usb_owned(void) { return false; }\n"
                "static inline void orb_sd_lock(void) {}\nstatic inline void orb_sd_unlock(void) {}\n"
                "static inline bool orb_sd_hushed(void) { return false; }\n"
                "static inline uint32_t orb_sd_write_idle_ms(void) { return 100000; }\n"
                "static inline bool orb_sd_write_begin(void) { return true; }\n"
                "static inline void orb_sd_write_end(void) {}\n",
    "orb_strip.h": "#pragma once\nstatic inline bool orb_strip_active(void) { return false; }\n",
    "orb_theme.h": "#pragma once\nstatic inline bool orb_theme_upload_busy(void) { return false; }\n",
    "orb_usb_msc.h": "#pragma once\nstatic inline bool orb_usb_msc_window_open(void) { return false; }\n",
    "input_router.h": "#pragma once\nstatic inline bool input_router_switching(void) { return false; }\n",
    "theme_strip.h": "#pragma once\nstatic inline bool theme_strip_active(void) { return false; }\n",
}

HARNESS = r"""
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
int64_t fake_now_us;
bool fake_card = true;
int glass_live;
#include "orb_app_blob.c"
static int fails, checks;
#define CK(c, m) do { checks++; if (!(c)) { fails++; printf("FAIL %s\n", m); } else printf("ok   %s\n", m); } while (0)
static void io(void) { int a, i; while (card_usable() && pick(&a, &i, true)) (void)run_job(a, i); }
static void pass_(int slot, bool on, int64_t at_s) { fake_now_us = at_s * 1000000; orb_blob_service(slot); orb_blob_note_glass(slot, on, fake_now_us); }
static uint8_t *body(uint32_t n, uint8_t seed) { uint8_t *p = orb_glass_alloc_only(n); for (uint32_t k = 0; k < n; k++) p[k] = (uint8_t)(seed + k * 7); return p; }
static bool same(const uint8_t *p, uint32_t n, uint8_t seed) { for (uint32_t k = 0; k < n; k++) if (p[k] != (uint8_t)(seed + k * 7)) return false; return p != NULL; }
int main(void)
{
    const uint32_t N = 40000;                      /* three pieces and a bit */
    CK(orb_blob_put(0, 0, body(N, 1), N) == ESP_OK && orb_blob_put(0, 1, body(N, 2), N) == ESP_OK, "two bodies kept");
    pass_(0, true, 0); pass_(0, true, 100);
    CK(orb_blob_state(0, 0) == ORB_BLOB_RAM && orb_blob_used(0) == 2 * N, "on the glass nothing moves");
    pass_(0, false, 200); pass_(0, false, 200 + ORB_BLOB_SHED_S - 1); io();
    CK(orb_blob_state(0, 0) == ORB_BLOB_RAM && orb_blob_used(0) == 2 * N, "off the glass under the shed wait: still in PSRAM");
    pass_(0, false, 200 + ORB_BLOB_SHED_S);
    CK(orb_blob_state(0, 0) == ORB_BLOB_MOVING, "then every body is parked");
    io(); pass_(0, false, 200 + ORB_BLOB_SHED_S + 1);
    CK(orb_blob_state(0, 0) == ORB_BLOB_CARD && orb_blob_state(0, 1) == ORB_BLOB_CARD && orb_blob_used(0) == 0 && glass_live == 0,
       "once written they hold no PSRAM");
    CK(orb_blob_len(0, 0) == N, "and their length still answers (the app does not fetch again)");
    pass_(0, false, 200 + ORB_BLOB_LINGER_S + 60); io();
    CK(orb_blob_state(0, 0) == ORB_BLOB_CARD && orb_blob_len(0, 1) == N, "past the linger they wait on the card, not freed");
    pass_(0, true, 2000);
    CK(orb_blob_load(0, 0) == ESP_OK && orb_blob_state(0, 0) == ORB_BLOB_MOVING, "back on the glass the app loads one");
    io(); pass_(0, true, 2001);
    uint32_t l = 0; const uint8_t *g = orb_blob_get(0, 0, &l);
    CK(orb_blob_state(0, 0) == ORB_BLOB_RAM && l == N && same(g, N, 1), "and it reads back byte for byte");
    pass_(0, false, 3000); pass_(0, false, 3000 + ORB_BLOB_SHED_S);
    CK(orb_blob_state(0, 0) == ORB_BLOB_CARD && orb_blob_used(0) == 0, "a body already on the card gives its PSRAM back at once");

    /* back before the park began */
    CK(orb_blob_put(1, 0, body(N, 3), N) == ESP_OK, "another app keeps one");
    pass_(1, true, 0); pass_(1, false, 10); pass_(1, false, 10 + ORB_BLOB_SHED_S);
    CK(orb_blob_state(1, 0) == ORB_BLOB_MOVING, "it goes off the glass and its park is asked");
    pass_(1, true, 20); io(); pass_(1, true, 21);
    CK(orb_blob_state(1, 0) == ORB_BLOB_RAM && orb_blob_used(1) == N, "back before blobio took it: the park is called off");
    pass_(1, false, 30); pass_(1, false, 30 + ORB_BLOB_SHED_S); io(); pass_(1, false, 31 + ORB_BLOB_SHED_S);
    CK(orb_blob_state(1, 0) == ORB_BLOB_CARD, "and the next time off the glass it parks again");

    /* a park blobio is already writing finishes */
    CK(orb_blob_put(3, 0, body(N, 5), N) == ESP_OK, "a third app keeps one");
    pass_(3, true, 0); pass_(3, false, 10); pass_(3, false, 10 + ORB_BLOB_SHED_S);
    s_b[3].e[0].running = true;                    /* blobio has taken it */
    pass_(3, true, 20);
    CK(s_b[3].e[0].job == J_WRITE, "back on the glass, a park already writing is not called off");
    s_b[3].e[0].running = false; io(); pass_(3, true, 21);
    CK(orb_blob_state(3, 0) == ORB_BLOB_CARD && orb_blob_used(3) == 0, "it ends on the card, and the app loads it from there");

    /* a card that will not take a park: what is left in PSRAM goes after the linger */
    CK(orb_blob_put(1, 1, body(N, 6), N) == ESP_OK, "a body the card will refuse");
    pass_(1, true, 4000); pass_(1, false, 4010); pass_(1, false, 4010 + ORB_BLOB_SHED_S);
    mkdir(BLOB_DIR "/s1-1.bin", 0777);             /* its file cannot open: the park fails */
    io(); pass_(1, false, 4011 + ORB_BLOB_SHED_S);
    CK(orb_blob_state(1, 1) == ORB_BLOB_RAM, "a refused park leaves the body in PSRAM");
    pass_(1, false, 4010 + ORB_BLOB_LINGER_S);
    CK(orb_blob_used(1) == 0, "and the linger frees it, as with no card");

    /* no card: the old rule */
    fake_card = false;
    CK(orb_blob_put(2, 0, body(N, 4), N) == ESP_OK, "with no card an app keeps one");
    pass_(2, true, 0); pass_(2, false, 10); pass_(2, false, 10 + ORB_BLOB_SHED_S + 60);
    CK(orb_blob_state(2, 0) == ORB_BLOB_RAM && orb_blob_used(2) == N, "off the glass it stays in PSRAM");
    CK(!orb_blob_shed(2), "a reclaim's shed answers false, so the caller frees as before");
    pass_(2, false, 10 + ORB_BLOB_LINGER_S);
    CK(orb_blob_state(2, 0) == ORB_BLOB_EMPTY && orb_blob_used(2) == 0, "and it goes after the linger");
    printf("%d/%d checks\n", checks - fails, checks);
    return fails ? 1 : 0;
}
"""


def run(src_text):
    with tempfile.TemporaryDirectory() as d:
        inc = os.path.join(d, "inc")
        os.makedirs(os.path.join(inc, "freertos"))
        os.makedirs(os.path.join(d, "card"))
        for name, text in STUBS.items():
            with open(os.path.join(inc, name), "w") as f:
                f.write(text)
        with open(os.path.join(ROOT, "main", "app", "orb_app_blob.h")) as f:
            hdr = f.read()
        with open(os.path.join(d, "orb_app_blob.h"), "w") as f:
            f.write(hdr)
        with open(os.path.join(d, "orb_app_blob.c"), "w") as f:
            f.write(src_text)
        with open(os.path.join(d, "t.c"), "w") as f:
            f.write(HARNESS)
        exe = os.path.join(d, "t")
        cc = subprocess.run(["gcc", "-std=gnu11", "-Wall", "-Werror", "-Wno-unused-function",
                             '-DORB_SD_BASE="%s"' % os.path.join(d, "card"),
                             "-I", d, "-I", inc, os.path.join(d, "t.c"), "-o", exe],
                            capture_output=True, text=True)
        if cc.returncode:
            return 2, cc.stderr
        r = subprocess.run([exe], capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout + r.stderr


def main():
    with open(SRC) as f:
        src = f.read()
    rc, out = run(src)
    print(out, end="")
    if rc:
        print("host_blob_test: FAIL")
        return 1
    if "--mutations" in sys.argv:
        caught = 0
        for a, b in MUTATIONS:
            if src.count(a) != 1:
                print("mutant anchor missing or repeated: %r" % a[:60])
                return 1
            mrc, _ = run(src.replace(a, b))
            ok = mrc == 1
            caught += ok
            print("%s mutant %r" % ("caught" if ok else "MISSED", a.strip()[:60]))
        print("%d/%d mutants caught" % (caught, len(MUTATIONS)))
        if caught != len(MUTATIONS):
            return 1
    print("host_blob_test: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
