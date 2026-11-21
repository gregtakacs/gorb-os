#!/usr/bin/env python3
"""Host bench for a map's views off the glass (main/map/orb_map.c, orb_map_note_glass).

The shipped file compiles here with host gcc against stub headers; the harness sets views'
states directly and drives orb_map_note_glass, holding it to the rulings:

- off the glass (a switch, Settings) every view goes at once, its raster freed
  (owner, 2026-11-07: no display buffers off the glass);
- under the app carousel (covered: not leaving, owner 2026-11-21) a READY view stays, raster and
  all, and no linger clock runs; a view still rendering goes (no card read under the
  carousel), and so does a closed view's raster;
- the app leaving after the carousel drops the kept view too.

Run:  python3 tools/host_map_glass_test.py              (rc 0 = pass)
      python3 tools/host_map_glass_test.py --mutations  (proves the checks bite)
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "main", "map", "orb_map.c")
MAP_INC = os.path.join(ROOT, "main", "map")

MUTATIONS = [
    ("        drop |= (a->v[i].raster || (a->v[i].opened_us && a->v[i].state == ORB_MAP_RENDERING)) &&\n"
     "                !(covered && a->v[i].state == ORB_MAP_READY);",
     "        drop |= a->v[i].raster && !(covered && a->v[i].state == ORB_MAP_READY);"),
    ("            if (covered && a->v[i].state == ORB_MAP_READY) continue;", ""),
    ("    if (!any || on_glass || covered) { a->off_since_us = 0; return; }",
     "    if (!any || on_glass) { a->off_since_us = 0; return; }"),
    ("    if (!on_glass && drop && (!s_busy", "    if (!on_glass && !covered && drop && (!s_busy"),
]

STUBS = {
    "esp_attr.h": "#pragma once\n#define EXT_RAM_BSS_ATTR\n",
    "esp_heap_caps.h": "#pragma once\n#include <stdlib.h>\n#define MALLOC_CAP_8BIT 1\n#define MALLOC_CAP_INTERNAL 2\n"
                       "#define MALLOC_CAP_SPIRAM 4\n"
                       "static inline void *heap_caps_malloc(size_t n, int c) { (void)c; return malloc(n); }\n"
                       "static inline void *heap_caps_calloc(size_t k, size_t n, int c) { (void)c; return calloc(k, n); }\n"
                       "static inline void heap_caps_free(void *p) { free(p); }\n",
    "esp_log.h": "#pragma once\n#include <stdio.h>\n#define ESP_LOGI(t, ...) ((void)(t), printf(\"     \" __VA_ARGS__), printf(\"\\n\"))\n"
                 "#define ESP_LOGW ESP_LOGI\n",
    "esp_timer.h": "#pragma once\n#include <stdint.h>\nextern int64_t fake_now_us;\n"
                   "static inline int64_t esp_timer_get_time(void) { return fake_now_us; }\n",
    "freertos/FreeRTOS.h": "#pragma once\n#include <stdint.h>\n#include <stdbool.h>\ntypedef void *SemaphoreHandle_t;\n"
                           "typedef void *QueueHandle_t;\ntypedef struct { int x; } StaticSemaphore_t;\n"
                           "typedef struct { int x; } StaticTask_t;\ntypedef uint8_t StackType_t;\n"
                           "#define pdTRUE 1\n#define pdMS_TO_TICKS(ms) (ms)\n#define portMAX_DELAY 0xFFFFFFFFu\n#define tskNO_AFFINITY 0x7FFFFFFF\n",
    "freertos/queue.h": "#pragma once\nstatic inline QueueHandle_t xQueueCreate(int n, int s) { (void)n; (void)s; return (QueueHandle_t)1; }\n"
                        "static inline int xQueueSend(QueueHandle_t q, const void *p, int t) { (void)q; (void)p; (void)t; return 1; }\n"
                        "static inline int xQueueReceive(QueueHandle_t q, void *p, uint32_t t) { (void)q; (void)p; (void)t; return 0; }\n"
                        "static inline void vQueueDelete(QueueHandle_t q) { (void)q; }\n"
                        "static inline int uxQueueMessagesWaiting(QueueHandle_t q) { (void)q; return 0; }\n",
    "freertos/semphr.h": "#pragma once\nextern int fake_busy;\n"
                         "static inline SemaphoreHandle_t xSemaphoreCreateMutexStatic(StaticSemaphore_t *b) { return b; }\n"
                         "static inline int xSemaphoreTake(SemaphoreHandle_t s, uint32_t t) { (void)s; (void)t; return !fake_busy; }\n"
                         "static inline int xSemaphoreGive(SemaphoreHandle_t s) { (void)s; return 1; }\n",
    "freertos/task.h": "#pragma once\nstatic inline void vTaskDelay(uint32_t t) { (void)t; }\n"
                       "static inline int xTaskCreateStaticPinnedToCore(void (*f)(void *), const char *n, int s, void *a, int p,\n"
                       "    StackType_t *k, StaticTask_t *b, int c) { (void)f; (void)n; (void)s; (void)a; (void)p; (void)k; (void)b; (void)c; return 1; }\n",
    "orb_app.h": "#pragma once\n#define ORB_APP_CAP 8\n",
    "orb_home.h": "#pragma once\n#include <stdbool.h>\n#include <stdint.h>\ntypedef struct { int32_t lat_e6, lon_e6; } orb_home_t;\n"
                  "static inline bool orb_home_get(orb_home_t *h) { (void)h; return false; }\n",
    "orb_places.h": "#pragma once\n#include <stdbool.h>\n#include <stdint.h>\n#define ORB_PLACES_N 3\n"
                    "typedef struct { int32_t lat_e6, lon_e6; } orb_place_rec_t;\n"
                    "static inline bool orb_places_get(int i, orb_place_rec_t *p) { (void)i; (void)p; return false; }\n",
    "orb_sd.h": "#pragma once\n#include <stdbool.h>\n#include <stdint.h>\n#define ORB_SD_BASE \"/nonexistent\"\n"
                "static inline bool orb_sd_mounted(void) { return false; }\nstatic inline bool orb_sd_usb_owned(void) { return false; }\n"
                "static inline void orb_sd_lock(void) {}\nstatic inline void orb_sd_unlock(void) {}\n"
                "static inline uint32_t orb_sd_write_idle_ms(void) { return 100000; }\n",
    "display.h": "#pragma once\n#include <stdbool.h>\n#define DISPLAY_URGENT_MAP 1\n"
                 "static inline void display_ring_urgent_for(int w, bool on) { (void)w; (void)on; }\n",
    "orb_glass.h": "#pragma once\n#include <stdlib.h>\nextern int glass_live;\n"
                   "static inline void *orb_glass_alloc(size_t n) { glass_live++; return malloc(n); }\n"
                   "static inline void orb_glass_free(void *p) { if (p) { glass_live--; free(p); } }\n",
}

HARNESS = r"""
#include <stdint.h>
int64_t fake_now_us;
int fake_busy;
int glass_live;
#include "orb_map.c"
static int fails, checks;
#define CK(c, m) do { checks++; if (!(c)) { fails++; printf("FAIL %s\n", m); } else printf("ok   %s\n", m); } while (0)
/* a view as orb_map_open and the map task leave it */
static void put(int app, int i, int32_t state)
{
    view_t *v = &s_a[app].v[i];
    v->state = state;
    v->opened_us = fake_now_us + 1;
    if (!v->raster) v->raster = orb_glass_alloc(64);
}
static void pass_(int app, bool on, bool cov, int64_t at_s)
{
    fake_now_us = at_s * 1000000;
    orb_map_note_glass(app, on, cov, fake_now_us);
}
int main(void)
{
    CK(ensure_started(), "the map task's lock and queue stand");
    /* a switch: everything goes */
    put(0, 0, ORB_MAP_READY);
    pass_(0, true, false, 0);
    CK(orb_map_ready(0, 1) == ORB_MAP_READY && glass_live == 1, "on the glass a ready view stands");
    pass_(0, false, false, 10);
    CK(orb_map_ready(0, 1) == ORB_MAP_ABSENT && s_a[0].v[0].raster == NULL && glass_live == 0,
       "a switch away: the view goes at once, its raster freed");

    /* the app carousel over it */
    put(1, 0, ORB_MAP_READY);
    const uint8_t *r = s_a[1].v[0].raster;
    pass_(1, true, false, 0); pass_(1, false, true, 1); pass_(1, false, true, 2 + LINGER_S);
    CK(orb_map_ready(1, 1) == ORB_MAP_READY && orb_map_raster_of(1, 1) == r,
       "under the app carousel a ready view stays, raster and all, past the linger");
    CK(s_a[1].off_since_us == 0, "and no linger clock runs while it is covered");
    pass_(1, true, false, 3 + LINGER_S);
    CK(orb_map_raster_of(1, 1) == r, "back on the glass it is the same view: nothing to render");

    /* covered with one view still rendering, and one closed */
    put(2, 0, ORB_MAP_READY);
    put(2, 1, ORB_MAP_RENDERING);
    const uint32_t seq = s_a[2].v[1].seq;
    pass_(2, false, true, 0);
    CK(orb_map_ready(2, 1) == ORB_MAP_READY, "covered: the ready view stays");
    CK(orb_map_ready(2, 2) == ORB_MAP_ABSENT && s_a[2].v[1].seq != seq && s_a[2].v[1].raster == NULL,
       "and the one still rendering goes (its render dropped, no card read under the carousel)");
    put(3, 0, ORB_MAP_READY);
    put(3, 1, ORB_MAP_READY);
    orb_map_close(3, 2);                             /* closed: its raster stays for reuse */
    const int before = glass_live;
    pass_(3, false, true, 0);
    CK(orb_map_ready(3, 1) == ORB_MAP_READY && s_a[3].v[1].raster == NULL && glass_live == before - 1,
       "covered: a closed view's raster is freed, the ready one kept");

    /* a rendering view with no raster yet goes too */
    s_a[4].v[0].state = ORB_MAP_READY; s_a[4].v[0].opened_us = 1; s_a[4].v[0].raster = orb_glass_alloc(64);
    s_a[4].v[1].state = ORB_MAP_RENDERING; s_a[4].v[1].opened_us = 1;
    pass_(4, false, true, 0);
    CK(orb_map_ready(4, 2) == ORB_MAP_ABSENT && orb_map_ready(4, 1) == ORB_MAP_READY,
       "covered: a render queued with no raster yet is dropped as well");

    /* the carousel ends on another app: a leave */
    pass_(1, false, true, 5000); pass_(1, false, false, 5001);
    CK(orb_map_ready(1, 1) == ORB_MAP_ABSENT && s_a[1].v[0].raster == NULL,
       "leaving after the carousel: the kept view goes as at any switch");

    /* a render holding the lock: next pass */
    put(5, 0, ORB_MAP_READY);
    fake_busy = 1; pass_(5, false, false, 0);
    CK(orb_map_ready(5, 1) == ORB_MAP_READY, "a render running: nothing freed under it");
    fake_busy = 0; pass_(5, false, false, 1);
    CK(orb_map_ready(5, 1) == ORB_MAP_ABSENT, "the next pass frees it");
    printf("%d/%d checks\n", checks - fails, checks);
    return fails ? 1 : 0;
}
"""


def run(src_text):
    with tempfile.TemporaryDirectory() as d:
        inc = os.path.join(d, "inc")
        os.makedirs(os.path.join(inc, "freertos"))
        for name, text in STUBS.items():
            with open(os.path.join(inc, name), "w") as f:
                f.write(text)
        with open(os.path.join(d, "orb_map.c"), "w") as f:
            f.write(src_text)
        with open(os.path.join(d, "t.c"), "w") as f:
            f.write(HARNESS)
        exe = os.path.join(d, "t")
        cc = subprocess.run(["gcc", "-std=gnu11", "-Wall", "-Werror", "-Wno-unused-function",
                             "-I", d, "-I", inc, "-I", MAP_INC, os.path.join(d, "t.c"),
                             os.path.join(MAP_INC, "orb_map_raster.c"), "-o", exe, "-lm"],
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
    ok = rc == 0
    if "--mutations" in sys.argv:
        caught = 0
        for old, new in MUTATIONS:
            if old not in src:
                print("mutation does not apply: %r" % old[:60])
                ok = False
                continue
            mrc, mout = run(src.replace(old, new, 1))
            if mrc == 2:
                print("mutant does not compile: %r" % new[:60])
                ok = False
                continue
            caught += mrc != 0
            print("%s mutant %r" % ("caught" if mrc else "MISSED", (new or "(deleted)")[:60]))
        print("%d/%d mutants caught" % (caught, len(MUTATIONS)))
        ok = ok and caught == len(MUTATIONS)
    print("host_map_glass_test: %s" % ("ok" if ok else "FAILED"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
