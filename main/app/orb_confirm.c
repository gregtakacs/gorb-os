/* orb_confirm.c — FreeRTOS glue around the confirm core (K1 step 2).
 *
 * The asker blocks here, not the glass: h_ota runs on an httpd worker, and the
 * upload's remaining bytes wait in TCP while the owner decides. The card is
 * painted and answered on the LVGL task (menu_view_confirm_gate), which is the
 * one task this file refuses to block — an ask from the task that paints the
 * card would wait on itself, so it answers ORB_CONFIRM_BUSY without waiting.
 *
 * One mutex guards the core and the asker's handle; the wake is a task
 * notification, so exactly the blocked task moves.
 */
#include "orb_confirm.h"

#include <pthread.h>
#include <string.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_timer.h"
#include "esp_attr.h"         /* EXT_RAM_BSS_ATTR */

EXT_RAM_BSS_ATTR static orb_confirm_core_t s_core;   /* PSRAM: internal RAM is the radio's (integration-9) */
static TaskHandle_t s_asker;                 /* the task blocked in ask()      */
static bool s_notice;                        /* BF §16: the card up is a notice */
static pthread_mutex_t s_mux = PTHREAD_MUTEX_INITIALIZER;
/* The LVGL task's name, set by both of its xTaskCreatePinnedToCore calls in
 * main.c. Named, not handle-shared: the task is born long before any ask, and
 * one strcmp is the whole coupling. */
#define ORB_CONFIRM_UI_TASK "lvgl"

static int64_t now_us(void) { return esp_timer_get_time(); }

/* ki-1: the other cards' guard, installed once by orb_net's gate_auth_init before any asker
 * exists (the httpd is only up after it returns true), so the pair needs no lock of its own.
 * enter runs before this file takes s_mux and leaves by the time the wait loop starts: the
 * one lock order is s_auth_mu, then the confirm lock — never the other way round. */
static void no_guard_leave(void) { }
static bool (*s_guard_enter)(void);
/* Never NULL: an ask on a boot whose gate_auth_init failed before installing the pair (no
 * PSRAM, no mutex) still calls leave on every path, and must not jump through NULL. */
static void (*s_guard_leave)(void) = no_guard_leave;

void orb_confirm_install_guard(bool (*enter)(void), void (*leave)(void))
{
    s_guard_enter = enter;
    s_guard_leave = leave ? leave : no_guard_leave;
}

bool orb_confirm_busy(void)
{
    pthread_mutex_lock(&s_mux);
    const bool b = s_asker != NULL ||
        orb_confirm_core_poll(&s_core, now_us()) == ORB_CONFIRM_CORE_PENDING;
    pthread_mutex_unlock(&s_mux);
    return b;
}

bool orb_confirm_would_busy(void)
{
    const char *me = pcTaskGetName(NULL);
    if (me && strcmp(me, ORB_CONFIRM_UI_TASK) == 0) return true;   /* the ask's own refusal */
    /* F14: the ask's two BUSY verdicts, in the ask's lock order — the other cards on their
     * lock first, then the confirm lock (inside orb_confirm_busy) — and nothing armed. */
    const bool held = s_guard_enter != NULL && s_guard_enter();
    const bool busy = held || orb_confirm_busy();
    s_guard_leave();
    return busy;
}

static orb_confirm_t ask_card(const char *title, const char *body, uint32_t timeout_ms, bool notice,
                              bool keep, bool *took);

orb_confirm_t orb_confirm_ask(const char *title, const char *body, uint32_t timeout_ms)
{
    return ask_card(title, body, timeout_ms, false, false, NULL);
}

orb_confirm_t orb_confirm_ask_keep(const char *title, const char *body, uint32_t timeout_ms,
                                   bool *took)
{
    if (took) *took = false;
    return ask_card(title, body, timeout_ms, false, true, took);
}

/* F5: what the card's exit said, for the keep-asker waiting on it. */
static bool s_off_took;

bool orb_confirm_card_off(bool took)
{
    pthread_mutex_lock(&s_mux);
    const bool keep = orb_confirm_core_card_off(&s_core);
    s_off_took = took;
    pthread_mutex_unlock(&s_mux);
    return keep;
}

orb_confirm_t orb_confirm_notice(const char *title, const char *body, uint32_t timeout_ms)
{
    return ask_card(title, body, timeout_ms, true, false, NULL);
}

bool orb_confirm_is_notice(void)
{
    pthread_mutex_lock(&s_mux);
    const bool n = s_notice && orb_confirm_core_poll(&s_core, now_us()) == ORB_CONFIRM_CORE_PENDING;
    pthread_mutex_unlock(&s_mux);
    return n;
}

static orb_confirm_t ask_card(const char *title, const char *body, uint32_t timeout_ms, bool notice,
                              bool keep, bool *took)
{
    /* Never the LVGL task: the card that answers this ask is painted there, so
     * blocking it would freeze the glass and the answer both. */
    const char *me = pcTaskGetName(NULL);
    if (me && strcmp(me, ORB_CONFIRM_UI_TASK) == 0) return ORB_CONFIRM_BUSY;

    /* ki-1: ask the other cards first, on their lock and before ours — and give that
     * lock back on every path below, exactly once, before this task waits on the knob. */
    const bool held = s_guard_enter ? s_guard_enter() : false;

    pthread_mutex_lock(&s_mux);
    if (held) {
        pthread_mutex_unlock(&s_mux);
        s_guard_leave();
        return ORB_CONFIRM_BUSY;                /* a pairing or reset card is up; try again */
    }
    const int e = orb_confirm_core_ask(&s_core, title, body, now_us(),
                                       (int64_t)timeout_ms * 1000);
    if (e == -1) { pthread_mutex_unlock(&s_mux); s_guard_leave(); return ORB_CONFIRM_BUSY; }
    if (e < 0) {
        /* A malformed ask is a programming error, not an owner's no. Log-free
         * by design: the caller built the words, so the caller can ESP_LOGE it
         * with its own context. The answer is its own (BAD): never YES, and never
         * NO either, which a caller may store as the owner's refusal (v1.9.9
         * bench B2: a firmware offer declined with no hand on the knob). */
        pthread_mutex_unlock(&s_mux);
        s_guard_leave();
        return ORB_CONFIRM_BAD;
    }
    if (keep) orb_confirm_core_keep(&s_core);   /* F5: a yes leaves the glass on home */
    s_asker = xTaskGetCurrentTaskHandle();
    s_notice = notice;
    /* Drain any stale notification a previous aborted ask could have left. */
    (void)xTaskNotifyWait(0, 0xFFFFFFFFu, NULL, 0);
    pthread_mutex_unlock(&s_mux);
    s_guard_leave();                            /* never hold s_auth_mu through the wait */

    int state;
    for (;;) {
        /* Wait to the deadline, not to the timeout: an early wake is either
         * the answer or a spurious tick, and the remaining time is recomputed
         * under the same deadline the core holds. */
        pthread_mutex_lock(&s_mux);
        state = orb_confirm_core_poll(&s_core, now_us());
        const int64_t left = orb_confirm_core_left_us(&s_core, now_us());
        pthread_mutex_unlock(&s_mux);
        if (state != ORB_CONFIRM_CORE_PENDING) break;
        const TickType_t ticks = pdMS_TO_TICKS((uint32_t)(left / 1000) + 1);
        (void)xTaskNotifyWait(0, 0xFFFFFFFFu, NULL, ticks);
    }

    pthread_mutex_lock(&s_mux);
    const int got = orb_confirm_core_consume(&s_core);
    s_asker = NULL;
    s_notice = false;
    pthread_mutex_unlock(&s_mux);

    /* F5: a kept yes returns once the card is off the glass, so the asker's park starts on a
     * settled home and reads where the card stood. Polled, bounded: a card whose exit never
     * runs (the gate never saw the ask up) costs the asker a second, not the update. */
    if (keep && got == ORB_CONFIRM_CORE_YES) {
        const int64_t until = now_us() + (int64_t)ORB_CONFIRM_OFF_WAIT_MS * 1000;
        for (;;) {
            pthread_mutex_lock(&s_mux);
            const bool off = s_core.off;
            const bool t = s_off_took;
            pthread_mutex_unlock(&s_mux);
            if (off) { if (took) *took = t; break; }
            if (now_us() >= until) break;
            vTaskDelay(pdMS_TO_TICKS(10));
        }
    }

    switch (got) {
        case ORB_CONFIRM_CORE_YES: return ORB_CONFIRM_YES;
        case ORB_CONFIRM_CORE_NO:  return ORB_CONFIRM_NO;
        default:                   return ORB_CONFIRM_TIMEOUT;
    }
}

bool orb_confirm_pending(const char **title, const char **body, uint32_t *left_ms)
{
    bool pending = false;
    pthread_mutex_lock(&s_mux);
    if (orb_confirm_core_poll(&s_core, now_us()) == ORB_CONFIRM_CORE_PENDING) {
        if (title) *title = s_core.title;
        if (body)  *body  = s_core.body;
        if (left_ms)
            *left_ms = (uint32_t)((orb_confirm_core_left_us(&s_core, now_us()) + 999999) / 1000000);
        pending = true;
    }
    pthread_mutex_unlock(&s_mux);
    return pending;
}

void orb_confirm_answer(bool yes)
{
    pthread_mutex_lock(&s_mux);
    const int before = orb_confirm_core_poll(&s_core, now_us());
    orb_confirm_core_answer(&s_core, yes, now_us());
    if (before == ORB_CONFIRM_CORE_PENDING &&
        (s_core.state == ORB_CONFIRM_CORE_YES || s_core.state == ORB_CONFIRM_CORE_NO) &&
        s_asker)
        xTaskNotifyGive(s_asker);
    pthread_mutex_unlock(&s_mux);
}
