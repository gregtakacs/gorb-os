/* orb_face_time.c — the T5 face-time meter's glue (see orb_face_time.h, orb_face_time_core.h).
 *
 * The facts T5 is decided on, each from the module that owns it:
 *   - which app is on the glass: input_router_current() (the shell is an entry too, and an
 *     entry of kind SHELL is not an app), and whether anything is over it - the app carousel,
 *     the theme carousel, a switch still on its way to the glass, a pairing or confirm card;
 *   - which theme the paint path draws: orb_theme_live_slug() names the app it belongs to,
 *     orb_theme_pool_stem() its id (the card stem the check-in's pairs carry);
 *   - whether the display is awake: idle_dim - dimmed counts, a level of 0 is a dark glass;
 *   - the UTC day: the wall clock, only once orb_net_time_synced() says it is real.
 * Sampled on the LVGL task, where the router and the theme bind run, once a second. The
 * table is read by the check-in on the studio task, so both sides take the one lock. */
#include "orb_face_time.h"
#include "orb_face_time_core.h"

#include <string.h>
#include <time.h>

#include "esp_attr.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"

#include "idle_dim.h"
#include "input_router.h"
#include "orb_app.h"
#include "orb_confirm.h"
#include "orb_net.h"
#include "orb_strip.h"
#include "orb_theme.h"
#include "theme_strip.h"

#define FACE_TICK_MS 1000u   /* one sample a second: well inside ORB_FACE_GAP_MS */

EXT_RAM_BSS_ATTR static orb_face_t s_face;   /* ~4.5 KB: PSRAM, like the studio's own lists */
static bool              s_face_ready;
static uint32_t          s_face_last_ms;

static StaticSemaphore_t s_lock_buf;
static SemaphoreHandle_t s_lock;
static portMUX_TYPE      s_lock_init = portMUX_INITIALIZER_UNLOCKED;

static void face_lock(void)
{
    if (!s_lock) {
        taskENTER_CRITICAL(&s_lock_init);
        if (!s_lock) s_lock = xSemaphoreCreateMutexStatic(&s_lock_buf);
        taskEXIT_CRITICAL(&s_lock_init);
    }
    xSemaphoreTake(s_lock, portMAX_DELAY);
}

static void face_unlock(void) { xSemaphoreGive(s_lock); }

static int64_t utc_now(bool synced)
{
    return synced ? (int64_t)time(NULL) : -1;
}

void orb_face_time_poll(void)
{
    const uint32_t now = (uint32_t)(esp_timer_get_time() / 1000);
    if (s_face_ready && now - s_face_last_ms < FACE_TICK_MS) return;

    const orb_app_t *app = input_router_current();
    const char *live = orb_theme_live_slug();
    char stem[ORB_THEME_HANDLE_MAX + 1];
    stem[0] = '\0';
    if (app && app->slug && live && live[0] && !strcmp(app->slug, live) &&
        !orb_theme_pool_stem(live, stem, sizeof stem))
        stem[0] = '\0';
    const orb_face_view_t v = {
        .app_slug   = app ? app->slug : NULL,
        .app_is_app = app && app->kind == ORB_APP_KIND_APP,
        .covered    = orb_strip_active() || theme_strip_active() || input_router_switching() ||
                      orb_net_card_on_glass() || orb_confirm_pending(NULL, NULL, NULL),
        .live_slug  = live && live[0] ? live : NULL,
        .stem       = stem[0] ? stem : NULL,
        .dimmed     = idle_dim_dimmed(),
        .lit_pct    = idle_dim_user_level(),
        .dim_pct    = idle_dim_dim_level(),
    };
    const char *id = orb_face_showing(&v);
    const bool synced = orb_net_time_synced();
    const int64_t utc = utc_now(synced);

    face_lock();
    if (!s_face_ready) orb_face_init(&s_face);
    orb_face_tick(&s_face, now, synced, utc, id);
    s_face_ready = true;
    face_unlock();
    s_face_last_ms = now;
}

void orb_face_time_fill(const orb_studio_theme_t *themes, int n, int32_t *out)
{
    const bool synced = orb_net_time_synced();
    const int64_t utc = utc_now(synced);
    face_lock();
    for (int i = 0; i < n; i++)
        out[i] = s_face_ready ? orb_face_secs(&s_face, themes[i].id, synced, utc) : -1;
    face_unlock();
}
