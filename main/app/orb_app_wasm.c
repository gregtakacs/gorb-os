/**
 * orb_app_wasm.c — the wasm3 behaviour module (docs/app-platform-plan.md D3/D20/D27,
 * §4.1, §8 P7.2). The one compiled iface every code-bearing .orbapp shares, resolved
 * through behaviour_kind == ORB_BEHAVIOUR_WASM exactly as the picker resolves through
 * ORB_BEHAVIOUR_COLOR_PICKER (D1/C6, and the append-only rule keeps the id stable).
 *
 * Two directions cross the boundary, and both are the SAME contract a compiled app
 * already meets (D15/D20):
 *   OS -> guest : the registry calls this file's iface hooks; each finds the calling
 *                 app's own M3 runtime (keyed by flash_slot, the row's stable id —
 *                 never the registry index, which a card removal renumbers) and runs
 *                 that entry point IF the module exported it. A missing export is a
 *                 skipped hook, exactly as a NULL hook is for a compiled app.
 *   guest -> OS : the broker table, bound here as wasm imports. Each import resolves
 *                 the calling app back from the runtime's userdata and calls the
 *                 matching orb_svc_t entry WITH that app, so the broker's own gate
 *                 (orb_grant_ok, checked inside every entry, never here) sees the
 *                 real app and its real caps. The shim adds no authority of its own.
 *
 * What is provable WITHOUT the engine: orb_wasm_plan() and the entry table. Both are
 * lifted verbatim by tools/host_orbapp_wasm_test.py the way that suite lifts
 * install_decide — hand-authored header words, refusal sentences compared, the load
 * decision mutated. The m3 calls below are thin wrappers the sentinel cannot run and
 * does not claim to; they are watched by the compiler, by the size quote recorded in
 * the P7.2 commit (they must pull the engine into the image or the tier is a lie),
 * and by the trap path that bills the C2 counter (P7.3 LANDED with this file: the
 * trap site calls orb_svc_note_fault, and the second strike releases the engine —
 * after that init_all's existing C2 gate keeps the row off the dial until reinstall).
 */
#include "orb_app_wasm.h"
#include "esp_attr.h"        /* RTC_NOINIT_ATTR: the slip count survives a soft reset */
#include "orb_io_window.h"   /* the time budget forgives a deadline lost to I/O */

#include <math.h>             /* the orb.sin/cos/... imports are the OS's libm */
#include <stdio.h>            /* snprintf — the C2 fault reason is built, not literal */
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "esp_heap_caps.h"      /* the guest image lives in PSRAM, not .bss — as the
                                 * settings scratch and art bank both do */
#include "esp_log.h"
#include "orb_app.h"            /* orb_app_t, orb_app_iface_t, ORB_APP_CAP, flash_slot */
#include "orb_svc.h"            /* orb_svc_table() — the imports forward to it */
#include "orb_ui.h"             /* the widget and canvas service behind ui_* / cv_* */
#include "orb_setui.h"          /* §57: the settings schema the option page is drawn from */
#include "orb_app_net.h"        /* the HTTPS service and credential store behind net_* */
#include "orb_stage.h"         /* the stage behind stage_* (D50) */
#include "orb_sound.h"          /* the owner's sound settings, the voices the stage leases */
#include "orb_clock3.h"         /* clk_sound_t: the theme records the stage hands over */
#include "orb_theme.h"          /* orb_theme_live_slug: whose theme the stage draws */
#include "orb_inflate.h"        /* §61: an icon's bytes are checked before they are kept */
#include "orb_sched.h"          /* orb_sched_burst, behind orb.burst */
#include "knob_accel.h"         /* a dial app's turns, accelerated (plan §51) */
#include "orb_units.h"     /* orb_units, behind orb.units (free) */
#include "orb_home.h"           /* orb_home_gen, behind orb.home_gen */
#include "orb_places.h"         /* orb_places_gen, behind orb.places_gen */
#include "orb_app_blob.h"       /* radar-plan §2.3: kept bodies */
#include "orb_map.h"            /* radar-plan §2.4: the OS maps */
#include "orb_ring.h"           /* §64.1 / ring-design: the OS ring, imp_ring_set/_clear */
#include "orb_press.h"          /* §64.13 / alerts-design: the OS lends a plain press, imp_press_claim/_lent */
#include "orb_map_credit.h"     /* radar-plan §2.4: the first map drawn shows the credit */
#include "orb_map_raster.h"     /* ORB_MAP_W: a view's raster, drawn onto the live layer */
#include "../gallery/orb_photos.h"  /* gal2-3: the two-plane photo viewer, the photo_* imports */
#include "../gallery/orb_photo.h"   /* §71.5: the owner test and the glass take in wasm_service */
#include "esp_timer.h"
#include <setjmp.h>
#include "esp_expression_with_stack.h"   /* the guest's own native stack, below */
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "orb_jobs.h"           /* settings writes leave the guest's stack for the worker */
#include "lvgl.h"               /* the beat timer; LVGL task only, like every hook */
#include "wasm3.h"
#include "orb_live_work.h" /* OS v1.2.38: the back copies' worker */
#include "orb_glass.h"   /* §6.21 */
#include "orb_strip.h"   /* theme-cache-plan ruling 2: the fill's face */

static const char *TAG = "appwasm";

/* One instance per flash slot that names the wasm tier. ORB_APP_CAP is the same 8 the
 * catalog caps installed apps at, so this array can never overflow the slots it maps. */
#define WASM_N_SLOTS  ORB_APP_CAP

/* Value-stack bytes m3 gives the guest before a deep recursion traps. Independent of
 * the D27 linear-memory cap: one bounds the call stack, the other the data. */
#ifndef ORB_WASM_STACK_BYTES
#define ORB_WASM_STACK_BYTES  8192u
#endif

/* ---- the entry-point vocabulary ------------------------------------------
 *
 * The fixed export names a guest uses to be called (apps/sdk/orb.h lists them for the
 * app's author). They are the wasm spelling of the orb_app_iface_t hooks, kept in one
 * table so the sentinel can pin every hook the shim may call and prove none is
 * invented at a call site. */
enum {
    W_INIT = 0, W_ACTIVATE, W_TICK, W_SUSPEND, W_RESUME, W_INPUT, W_SERVICE,
    W_SHOW, W_SET_ARMED,
    W_PUSH,      /* radar-plan §2.10, appended so every earlier index stands */
    W_COUNT
};

typedef struct {
    const char *export_name;   /* what the guest must export to be called */
    bool        required;      /* a module that omits this cannot LOAD */
} wasm_entry_t;

/* Only "orb_init" is required: a module that never builds itself is not an app. Every
 * other hook has a compiled-tier twin that is legitimately NULL for some apps (a
 * beat-less editor, a screen-less service), so it is optional. */
static const wasm_entry_t s_entries[W_COUNT] = {
    [W_INIT]      = { "orb_init",      true  },
    [W_ACTIVATE]  = { "orb_activate",  false },
    [W_TICK]      = { "orb_tick",      false },
    [W_SUSPEND]   = { "orb_suspend",   false },
    [W_RESUME]    = { "orb_resume",    false },
    [W_INPUT]     = { "orb_input",     false },
    [W_SERVICE]   = { "orb_service",   false },
    [W_SHOW]      = { "orb_show",      false },
    [W_SET_ARMED] = { "orb_set_armed", false },
    [W_PUSH]      = { "orb_push",      false },   /* radar-plan §2.10: having it is the opt-in */
};

/* ---- the pure load decision ----------------------------------------------
 *
 * No engine, no partition, no NVS. See the header's orb_wasm_plan contract; a change
 * here is tested by the sentinel, not on the dial. */
orb_wasm_plan_t orb_wasm_plan(const orbapp_hdr_t *h)
{
    orb_wasm_plan_t p = { .load = false, .mem_cap = 0, .why = NULL };

    /* A WASM-kind app that claims no code region is a contradiction the FORMAT 2
     * reader cannot see: it validates the code triple only when code_size is
     * non-zero. Here "there is a module" stops being assumed and becomes a fact, so
     * refuse the empty case rather than hand m3_ParseModule a null. */
    if (h->code_size == 0) {
        p.why = "the app names the wasm tier but carries no code — re-export it";
        return p;
    }
    /* D27, the runtime twin of the installer's Gate 1b: the manifest word is the
     * whole of the owner's consent to this much memory. It must be positive (a zero
     * bound allocates nothing, so the module cannot run) and within the firmware's
     * ceiling. The installer refused a larger word before the erase; the loader
     * re-checks because it is the last place the number is read before it becomes a
     * real allocation. */
    if (h->wasm_mem_max == 0 || h->wasm_mem_max > ORB_WASM_MEM_MAX) {
        p.why = "the app asks for more memory than this dial can give it";
        return p;
    }
    p.load = true;
    p.mem_cap = h->wasm_mem_max;
    return p;
}

/* ---- per-slot engine state ------------------------------------------------ */

#define REPLY_MAX 64             /* one option row's label or value, the menu's width */

typedef struct {
    IM3Environment env;
    IM3Runtime     rt;
    IM3Module      mod;          /* non-NULL only between Parse and Load; after Load
                                  * the runtime owns it (wasm3.h:378) so it is NULLed */
    uint8_t       *code;         /* PSRAM copy of the image; ours to free, see below */
    IM3Function    fn[W_COUNT];  /* resolved exports; NULL where the module omits one */
    orb_app_t     *app;          /* the row this instance answers to */
    bool           armed;        /* the armed state the guest last answered */
    bool           dial;         /* orb_knob_dial: every turn is the app's (plan §51) */
    knob_accel_t   accel;        /* a dial app's acceleration state */
    bool           on_glass;     /* between activate/resume and suspend */
    uint32_t       beat_ms;      /* the beat the broker granted, 0 = none */
    lv_timer_t    *beat;         /* runs orb_tick while on the glass */
    char           label[REPLY_MAX], value[REPLY_MAX];
    struct cfg_ent *cfg;         /* the settings mirror, one per declared setting */
    uint32_t       cfg_seen;     /* the broker's cfg_gen the mirror was read at */
    uint32_t       cfg_local;    /* moves on every mirror change: orb.cfg_gen */
    uint32_t       cfg_pending;  /* a flush job posted to the worker, not yet finished */
    uint32_t       cfg_dirty;    /* settings written in the mirror, not yet stored (bit = index) */
    bool           cfg_stale;    /* the broker refused a write: re-read at next call */
    bool           stage;        /* the live theme is this app's: it owns the stage */
    uint32_t       wake_ms;      /* §64.6: this app's last orb_wake uptime stamp, 0 = never;
                                  * the once-a-minute rate limit. Reset with the rest of the
                                  * row in slot_release, so a wake does not survive an
                                  * uninstall and a restarted app gets a fresh minute. */
    uint8_t       *icon;         /* §61: the app's icon (orb.icon), deflated disc, PSRAM */
    uint32_t       icon_n;
    uint16_t       icon_side;
    orbapp_hdr_t   hdr;          /* the header orb_wasm_load was given: a restart reloads the
                                  * same module without reading the slot's flash again */
    uint32_t       code_len;     /* the byte count that came with it */
    bool           init_themed;  /* its orb_init ran with a stage: theme-cache-plan §2.4 and
                                  * the no-reboot restart, which decides from this half alone */
} wasm_slot_t;

static wasm_slot_t s_slot[WASM_N_SLOTS];

static wasm_slot_t *slot_of_app(const orb_app_t *app);
static esp_err_t    wasm_restart(orb_app_t *app, const char *why);

/* m3 hands a raw import the runtime, not the app. This finds the slot a runtime came
 * from so the import can forward to the broker with its real caller. Linear over 8 —
 * no hash is worth 8 entries. */
static wasm_slot_t *slot_of_runtime(IM3Runtime rt)
{
    for (int i = 0; i < WASM_N_SLOTS; i++)
        if (s_slot[i].rt == rt) return &s_slot[i];
    return NULL;
}

static int slot_index(const wasm_slot_t *s) { return (int)(s - s_slot); }

/* Release one slot's engine state. m3's teardown order: the runtime owns the module
 * once LoadModule took it, so FreeRuntime frees the module — only a never-loaded
 * module needs m3_FreeModule, and the failure paths below do that by hand. The app's
 * page and its beat go with it. Idempotent and zeroes the row, so a double unload is
 * harmless. */
static void slot_release(wasm_slot_t *s)
{
    if (s->beat) lv_timer_delete(s->beat);
    orb_ui_release(slot_index(s));
    orb_app_net_release(slot_index(s));
    orb_blob_free_all(slot_index(s));
    orb_map_release_app(slot_index(s));
    orb_photos_release(slot_index(s));            /* gal2-3: forget the card, free the pair */
    orb_ring_drop(slot_index(s));   /* the OS ring: an uninstalled app's record goes with it */
    orb_press_drop(slot_index(s));  /* §64.13: its lent-press claim, and queued presses, go too */
    /* §64.6: no explicit wake drop — the memset below zeroes s->wake_ms, so an app that
     * leaves and comes back has a fresh minute and its last wake is not held against it. */
    if (s->rt) m3_FreeRuntime(s->rt);
    if (s->env) m3_FreeEnvironment(s->env);
    if (s->code) heap_caps_free(s->code);
    /* A settings flush in flight reads s->cfg: let it finish (it is the worker's one job and a
     * few NVS writes), and leak the mirror rather than free it under a flush that overran. */
    __atomic_store_n(&s->cfg_dirty, 0u, __ATOMIC_RELEASE);
    for (int w = 0; w < 50 && __atomic_load_n(&s->cfg_pending, __ATOMIC_ACQUIRE) && !orb_jobs_on_worker(); w++)
        vTaskDelay(pdMS_TO_TICKS(10));
    if (s->cfg) {
        if (__atomic_load_n(&s->cfg_pending, __ATOMIC_ACQUIRE))
            ESP_LOGW(TAG, "a settings flush outlived its app's release: its mirror is kept");
        else heap_caps_free(s->cfg);
    }
    if (s->icon) heap_caps_free(s->icon);
    memset(s, 0, sizeof *s);
}

/* ---- the guest's native stack ----------------------------------------------
 *
 * wasm3 is a threaded interpreter that leans on tail calls, and the Xtensa windowed
 * ABI GCC builds this firmware with cannot make one: every op a guest executes is a
 * native frame until its block returns. The picker's orb_init alone ran the LVGL
 * task's 8 KB stack into the heap on the bench (2026-11-01: a LoadProhibited inside
 * heap_caps_malloc, called from m3's lazy compile, under ~60 nested op frames). So
 * every guest call runs on one shared stack of its own, sized for the interpreter and
 * placed in PSRAM, where 64 KB costs nothing the dial can feel; internal RAM has no
 * such block to give.
 *
 * A PSRAM stack carries one rule: no flash operation may run on it, because a flash
 * write or read disables the cache that PSRAM is reached through. That is why the
 * settings imports answer from a RAM mirror and post their writes to the jobs worker
 * (below), and why a trap's C2 bill — an NVS write — is paid after the call returns to
 * the task's own stack, never inside it. Every other import is RAM-only. */
#ifndef ORB_WASM_NATIVE_STACK
#define ORB_WASM_NATIVE_STACK (64u * 1024u)
#endif
#define XSTACK_FILL 0xA5u

static uint8_t          *s_xstack;
static SemaphoreHandle_t s_xlock;
static struct {
    IM3Function  f;
    uint32_t     argc;
    const void **argv;
    M3Result     r;
} s_xcall;

/* The wrapper's stages, timed (flights fps bench): the sync before, the call on the
 * guest stack, and the whole guest_call around it. */
static uint64_t s_ovh_sync_us, s_ovh_m3_us, s_ovh_gc_us;

static void xcall_fn(void)
{
    const int64_t t0 = esp_timer_get_time();
    s_xcall.r = m3_Call(s_xcall.f, s_xcall.argc, s_xcall.argv);
    s_ovh_m3_us += (uint64_t)(esp_timer_get_time() - t0);
}

/* ---- the time budget (§43.4) ----------------------------------------------------
 * A guest runs on the LVGL task, so one that loops forever is a frozen dial. wasm3 has
 * no instruction budget of its own; it calls the weak m3_Yield() on every call and —
 * by the recorded addition in components/wasm3 — on every loop iteration, and this
 * file's strong m3_Yield answers a trap once the call's deadline passed. The deadline
 * is an esp_timer that only sets a flag, so the check on the hot path is one load. The
 * trap bills C2 exactly like any other: a second overrun quarantines the app.
 *
 * Wall time is only the guest's own when nothing heavy shares the board. A deadline
 * that lands while a large transfer runs, or after one started during the call
 * (orb_io_window.h), re-arms for another slice instead of trapping, up to
 * ORB_WASM_IO_SLIP_MS of extra time per call: a guest starved by a 3 MB upload is
 * not a runaway, and one that really spins still traps once the slip is spent. */
#ifndef ORB_WASM_INIT_BUDGET_MS
#define ORB_WASM_INIT_BUDGET_MS 1000u   /* orb_init: builds the page, compiles on first use */
#endif
#ifndef ORB_WASM_CALL_BUDGET_MS
#define ORB_WASM_CALL_BUDGET_MS 250u    /* every other entry; the shipped apps use < 40 ms */
#endif
#ifndef ORB_WASM_IO_SLIP_MS
#define ORB_WASM_IO_SLIP_MS     2000u   /* extra time one call may get while I/O runs */
#endif

static const char s_overrun_trap[] = "[trap] the app ran past its time budget";
static esp_timer_handle_t s_budget;
static volatile bool      s_overrun;
static uint32_t           s_budget_ms = ORB_WASM_CALL_BUDGET_MS;
static uint32_t           s_slip_ms;      /* extra time this call has had      */
static uint32_t           s_call_gen;     /* the I/O window's gen it last saw  */
/* Deadlines forgiven since power-on. RTC memory survives the software reset a theme
 * store ends in, which is the transfer most likely to cost a guest its deadline, so a
 * bench can read the count after the reboot (the magic says the word is ours). */
#define SLIPS_MAGIC 0x51195EEDu
static RTC_NOINIT_ATTR uint32_t s_slips_magic;
static RTC_NOINIT_ATTR uint32_t s_slips;

/* The deadline. It is an esp_timer callback, so it may re-arm its own timer. */
static void budget_fire(void *arg)
{
    (void)arg;
    const uint32_t gen = orb_io_heavy_gen();
    const bool io = orb_io_heavy_now() || gen != s_call_gen;
    if (io && s_slip_ms + s_budget_ms <= ORB_WASM_IO_SLIP_MS) {
        s_slip_ms += s_budget_ms;
        s_call_gen = gen;                 /* the next slice needs I/O of its own */
        if (s_slips_magic != SLIPS_MAGIC) { s_slips_magic = SLIPS_MAGIC; s_slips = 0; }
        s_slips++;
        esp_timer_start_once(s_budget, (uint64_t)s_budget_ms * 1000u);
        return;
    }
    s_overrun = true;
}

uint32_t orb_wasm_budget_slips(void)
{
    return s_slips_magic == SLIPS_MAGIC ? s_slips : 0;
}

M3Result m3_Yield(void)
{
    return s_overrun ? s_overrun_trap : m3Err_none;
}

/* The switch onto the guest stack, without the refill. ESP-IDF's
 * esp_execute_shared_stack_function() memsets the whole borrowed stack to 0xa5 on
 * every call, inside a critical section: 64 KB of PSRAM written ~70 times a second with
 * the core's interrupts off, ~1.8 ms a call, measured as 125 of the 165 ms a second the
 * guests cost the display task (flights fps bench, 2026-11-04). This is the same switch
 * through the same trampoline (expression_with_stack_asm.S reads the four globals
 * below), with the fill done once at allocation: the FreeRTOS canary reads only the
 * stack's base, which a guest reaches only by overflowing it, and
 * orb_wasm_stack_peak() becomes the high-water since boot its comment already claims.
 * This file is the trampoline's only caller in the image. */
extern StackType_t *xtensa_shared_stack;
extern shared_stack_function xtensa_shared_stack_callback;
extern jmp_buf xtensa_shared_stack_env;
extern bool xtensa_shared_stack_function_done;
extern void esp_shared_stack_invoke_function(void);

static portMUX_TYPE s_xmux = portMUX_INITIALIZER_UNLOCKED;
static void        *s_own_stack;            /* the task's pxStack while the guest runs */
/* The task on the guest stack, NULL when nobody is. Set and cleared under s_xlock, so "am I
 * already on it" is a question about this task, not about the board: another task's load
 * must wait for the lock, never run on its own stack because someone else is on this one.
 * PSRAM, so F26 costs the boot's internal RAM nothing. */
EXT_RAM_BSS_ATTR static TaskHandle_t s_xowner;
/* What the function on the guest stack works on, handed over under the lock: two tasks' loads
 * must never share one record. */
EXT_RAM_BSS_ATTR static void *s_xarg;

static bool on_xstack(void) { return s_xowner != NULL && s_xowner == xTaskGetCurrentTaskHandle(); }

static void xstack_run(shared_stack_function fn, void *arg)
{
    xSemaphoreTake(s_xlock, portMAX_DELAY);
    s_xowner = xTaskGetCurrentTaskHandle();
    s_xarg = arg;
    portENTER_CRITICAL(&s_xmux);
    xtensa_shared_stack_function_done = false;
    StaticTask_t *cur = (StaticTask_t *)xTaskGetCurrentTaskHandle();
    s_own_stack = cur->pxDummy6;
    cur->pxDummy6 = (void *)s_xstack;        /* the canary is read from here */
    xtensa_shared_stack = (StackType_t *)(((uintptr_t)(s_xstack + ORB_WASM_NATIVE_STACK) - 16u)
                                          & ~(uintptr_t)0xfu);
    xtensa_shared_stack_callback = fn;
    portEXIT_CRITICAL(&s_xmux);

    setjmp(xtensa_shared_stack_env);
    if (!xtensa_shared_stack_function_done) esp_shared_stack_invoke_function();

    portENTER_CRITICAL(&s_xmux);
    ((StaticTask_t *)xTaskGetCurrentTaskHandle())->pxDummy6 = s_own_stack;
    portEXIT_CRITICAL(&s_xmux);
    s_xarg = NULL;
    s_xowner = NULL;
    xSemaphoreGive(s_xlock);
}

/* The guest stack and its lock, made on first use. NULL once both are there. */
static const char *xstack_ready(void)
{
    if (!s_xlock) s_xlock = xSemaphoreCreateMutex();
    if (!s_xstack) {
        s_xstack = heap_caps_malloc(ORB_WASM_NATIVE_STACK, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
        if (s_xstack) memset(s_xstack, XSTACK_FILL, ORB_WASM_NATIVE_STACK);
    }
    return (s_xstack && s_xlock) ? NULL : "no native stack for the guest";
}

/* F26: ENGINE work (a load, not a guest call: no budget, no settings sync) runs on the guest
 * stack too. wasm3 compiles a function on the native stack of whoever asks for it, and its
 * compiler recurses once per nested block: ~240 B a level on this build (CompileBlock-
 * Statements -> Compile_LoopOrBlock -> CompileBlock, from the xtensa .su). m3_FindFunction
 * compiles every export it resolves, so orb_wasm_load compiled them all on its caller's
 * stack. At boot that caller is main: 6 KB, ~1.3 KB of it the ladder's. The clock-art
 * clock's orb_tick nests 43 blocks deep, ~10 KB, so the load ran ~5 KB past the bottom of
 * main's stack into whatever the heap kept below it, and the next flash read waited forever
 * for the other core to park (Bronze, F26: task_wdt every 5 s, CPU 0 spinning in
 * spi_flash_disable_interrupts_caches_and_other_cpu, CPU 1 idle, the tick frozen). The
 * validator bounds nesting at d_m3ValCtrlDepth (64 here, ~15 KB), which the 64 KB guest stack
 * holds beside the interpreter's own frames. Parse, load, link and compile touch no flash, so
 * the PSRAM stack's one rule holds. Already on it (the same task, inside a guest call): run in
 * place. */
static const char *engine_run(shared_stack_function fn, void *arg)
{
    if (on_xstack()) {
        void *const outer = s_xarg;
        s_xarg = arg;
        fn();
        s_xarg = outer;
        return NULL;
    }
    const char *e = xstack_ready();
    if (e) return e;
    xstack_run(fn, arg);
    return NULL;
}

static M3Result guest_call(IM3Function f, uint32_t argc, const void *argv[])
{
    if (on_xstack()) return m3_Call(f, argc, argv);   /* nested: already on it */
    if (!s_budget) {
        const esp_timer_create_args_t a = { .callback = budget_fire, .name = "wasmbudget" };
        if (esp_timer_create(&a, &s_budget) != ESP_OK) s_budget = NULL;
    }
    const char *nostack = xstack_ready();
    if (nostack) return nostack;
    s_xcall.f = f;
    s_xcall.argc = argc;
    s_xcall.argv = argv;
    s_overrun = false;
    s_slip_ms = 0;
    s_call_gen = orb_io_heavy_gen();
    if (s_budget) esp_timer_start_once(s_budget, (uint64_t)s_budget_ms * 1000u);
    xstack_run(xcall_fn, NULL);
    if (s_budget) esp_timer_stop(s_budget);
    s_overrun = false;
    return s_xcall.r;
}

/* Bytes of the guest stack ever touched (it grows down from the top). */
uint32_t orb_wasm_stack_peak(void)
{
    if (!s_xstack) return 0;
    uint32_t i = 0;
    while (i < ORB_WASM_NATIVE_STACK && s_xstack[i] == XSTACK_FILL) i++;
    return ORB_WASM_NATIVE_STACK - i;
}

/* ---- the settings mirror -----------------------------------------------------
 *
 * One entry per declared setting, read through the broker's own cfg entries on the
 * task's stack (mirror_load runs before a guest call, never inside one). A guest read
 * answers from here; a guest write is validated here against the same descriptor the
 * broker checks, lands in the mirror at once, and is persisted by the broker's
 * cfg_set on the jobs worker. A change from outside (the LAN door, the dial's options
 * page) moves the broker's cfg_gen, and the next call re-reads — but not while one of
 * the app's own writes is still in flight, or the re-read would briefly hand it back
 * the value it just replaced. */
typedef struct cfg_ent {
    int32_t v;
    char    str[32];
} cfg_ent_t;

static void mirror_load(wasm_slot_t *s)
{
    orb_app_t *a = s->app;
    if (!a || a->n_settings <= 0 || !a->settings) return;
    if (!s->cfg) {
        s->cfg = heap_caps_calloc((size_t)a->n_settings, sizeof *s->cfg, MALLOC_CAP_SPIRAM);
        if (!s->cfg) return;
    }
    const orb_svc_t *svc = orb_svc_table();
    s->cfg_seen = orb_svc_cfg_gen(a);
    for (int i = 0; i < a->n_settings; i++) {
        const orb_setting_desc_t *d = &a->settings[i];
        cfg_ent_t *e = &s->cfg[i];
        if (d->type == ORB_SET_SECRET) continue;   /* §43: never in the app's reach */
        if (d->type == ORB_SET_STRING) {
            if (svc->cfg_get_str(a, d->id, e->str, sizeof e->str) != ESP_OK)
                snprintf(e->str, sizeof e->str, "%s", d->def_str);
        } else if (svc->cfg_get(a, d->id, &e->v) != ESP_OK) {
            e->v = d->def;
        }
    }
    s->cfg_stale = false;
    s->cfg_local++;
}

static void cfg_flush_kick(wasm_slot_t *s);

static void mirror_sync(wasm_slot_t *s)
{
    if (s->app) orb_svc_grants_warm(s->app);   /* the grant word is NVS too */
    if (!s->app) return;
    /* Writes the worker could not take yet are retried here, before every guest call; and the
     * mirror is never re-read over them, or the store's older value would come back as if the
     * owner had set it (the pomodoro's turn reverting, Bronze 2026-11-11). */
    if (__atomic_load_n(&s->cfg_dirty, __ATOMIC_ACQUIRE)) cfg_flush_kick(s);
    if (__atomic_load_n(&s->cfg_pending, __ATOMIC_ACQUIRE) ||
        __atomic_load_n(&s->cfg_dirty, __ATOMIC_ACQUIRE)) return;
    if (!s->cfg || s->cfg_stale || orb_svc_cfg_gen(s->app) != s->cfg_seen) mirror_load(s);
}

static int mirror_find(const wasm_slot_t *s, const char *id, bool want_str)
{
    const orb_app_t *a = s->app;
    if (!s->cfg || !a || !id) return -1;
    for (int i = 0; i < a->n_settings; i++)
        if (!strncmp(a->settings[i].id, id, sizeof a->settings[i].id) &&
            a->settings[i].type != ORB_SET_SECRET &&
            (a->settings[i].type == ORB_SET_STRING) == want_str)
            return i;
    return -1;
}

/* A guest's setting writes reach the store through one flush job at a time. The jobs worker
 * takes a single job (orb_jobs_post refuses while one is queued or running), so a write per
 * job lost the second of every pair an app wrote back to back -- and then re-read the store
 * over it. Now a write marks its setting dirty in the mirror and kicks a flush; a flush that
 * cannot be posted yet stays dirty and is kicked again from mirror_sync, before the app's next
 * call. The flush stores each dirty setting's mirror value as it is when the job runs: a write
 * landing mid-flush sets its bit again, so the last value always reaches the store. */
typedef struct { wasm_slot_t *s; } cfg_job_t;

static void cfg_job(void *arg)
{
    wasm_slot_t *s = ((const cfg_job_t *)arg)->s;
    const uint32_t m = __atomic_exchange_n(&s->cfg_dirty, 0u, __ATOMIC_ACQ_REL);
    for (int i = 0; s->app && s->cfg && i < s->app->n_settings && i < 32; i++) {
        if (!(m & (1u << i))) continue;
        const orb_setting_desc_t *d = &s->app->settings[i];
        esp_err_t e;
        if (d->type == ORB_SET_STRING) {
            char str[sizeof s->cfg[i].str];
            memcpy(str, s->cfg[i].str, sizeof str);
            str[sizeof str - 1] = 0;
            e = orb_svc_table()->cfg_set_str(s->app, d->id, str);
        } else {
            e = orb_svc_table()->cfg_set(s->app, d->id, s->cfg[i].v);
        }
        if (e != ESP_OK) {
            ESP_LOGW(TAG, "\"%s\" setting \"%s\" was not stored: %s",
                     s->app->slug, d->id, esp_err_to_name(e));
            s->cfg_stale = true;          /* the broker's refusal: its value is the truth */
        }
    }
    __atomic_store_n(&s->cfg_pending, 0u, __ATOMIC_RELEASE);
}

/* Post a flush unless one is already on its way; a busy worker leaves the bits for later. */
static void cfg_flush_kick(wasm_slot_t *s)
{
    uint32_t idle = 0u;
    if (!__atomic_compare_exchange_n(&s->cfg_pending, &idle, 1u, false,
                                     __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) return;
    cfg_job_t j = { .s = s };
    if (orb_jobs_post(cfg_job, &j, sizeof j) != ESP_OK)
        __atomic_store_n(&s->cfg_pending, 0u, __ATOMIC_RELEASE);   /* retried from mirror_sync */
}

/* The mirror already holds the new value; this only gets it stored. Never refused for a busy
 * worker: the write is kept and lands on a later flush. */
static esp_err_t mirror_post(wasm_slot_t *s, int idx, bool is_str, int32_t v, const char *str)
{
    (void)is_str; (void)v; (void)str;
    if (idx < 0 || idx >= 32) return ESP_ERR_INVALID_ARG;
    __atomic_or_fetch(&s->cfg_dirty, 1u << idx, __ATOMIC_ACQ_REL);
    cfg_flush_kick(s);
    return ESP_OK;
}

/* ---- the broker, guest -> OS ---------------------------------------------
 *
 * Every import resolves its caller from the runtime and forwards to the broker or to
 * an OS service WITH that caller, so the broker's own gate (orb_grant_ok, inside every
 * broker entry) sees the real app and its real caps: the shim adds no authority of its
 * own. Services the broker table does not carry (widgets, canvas, logging, maths) are
 * gated here by the same orb_grant_ok, against the cap orb_svc.h files them under.
 *
 * Guest pointers are offsets into the module's own linear memory. m3ApiCheckMem traps
 * an access that leaves it, and a trap is a C2 strike against the app, never a read of
 * OS memory. Strings must be NUL-terminated inside that memory and inside GSTR_MAX. */

#define GSTR_MAX 512

#define CALLER()                                                         \
    wasm_slot_t *s = slot_of_runtime(runtime);                           \
    if (!s || !s->app) m3ApiTrap(m3Err_trapUnreachable)

/* A guest string, or NULL for a NULL pointer; traps past the module's memory. */
#define GET_STR(name)                                                    \
    m3ApiGetArg(uint32_t, name##_off);                                   \
    const char *name = NULL;                                             \
    if (name##_off) {                                                    \
        const size_t mem_n = m3_GetMemorySizeAt(_mem);                   \
        if (name##_off >= mem_n) m3ApiTrap(m3Err_trapOutOfBoundsMemoryAccess); \
        const size_t lim = mem_n - name##_off < GSTR_MAX ? mem_n - name##_off : GSTR_MAX; \
        name = (const char *)m3ApiOffsetToPtr(name##_off);               \
        if (!memchr(name, 0, lim)) m3ApiTrap(m3Err_trapOutOfBoundsMemoryAccess); \
    }

/* time */

m3ApiRawFunction(imp_now)                    /* i32 now(i64 *sec, i32 *frac_ns) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArgMem(int64_t *, p_sec);
    m3ApiGetArgMem(int32_t *, p_frac);
    m3ApiCheckMem(p_sec, 8);
    m3ApiCheckMem(p_frac, 4);
    time_t sec = 0; double frac = 0.0; bool synced = false;
    orb_svc_table()->now(s->app, &sec, &frac, &synced);
    m3ApiWriteMem64(p_sec, (int64_t)sec);
    m3ApiWriteMem32(p_frac, (int32_t)(frac * 1e9));
    m3ApiReturn(synced ? 1 : 0);
}

m3ApiRawFunction(imp_uptime_ms)
{
    m3ApiReturnType(uint32_t);
    CALLER();
    m3ApiReturn((uint32_t)(esp_timer_get_time() / 1000));
}

m3ApiRawFunction(imp_uptime_us)
{
    m3ApiReturnType(int64_t);
    CALLER();
    m3ApiReturn(esp_timer_get_time());
}

m3ApiRawFunction(imp_localtime)              /* i32 localtime(i64 t, orb_tm_t *out) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int64_t, t);
    m3ApiGetArgMem(int32_t *, out);
    m3ApiCheckMem(out, 9 * 4);
    if (!orb_grant_ok(s->app, CAP_TIME)) m3ApiReturn(ESP_ERR_NOT_ALLOWED);
    const time_t tt = (time_t)t;
    struct tm ti;
    if (!localtime_r(&tt, &ti)) m3ApiReturn(ESP_FAIL);
    const int32_t v[9] = { ti.tm_sec, ti.tm_min, ti.tm_hour, ti.tm_mday, ti.tm_mon,
                           ti.tm_year, ti.tm_wday, ti.tm_yday, ti.tm_isdst };
    for (int i = 0; i < 9; i++) m3ApiWriteMem32(&out[i], v[i]);
    m3ApiReturn(ESP_OK);
}

m3ApiRawFunction(imp_tz_offset)              /* i32 tz_offset(i64 t) -> minutes */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int64_t, t);
    int32_t off = 0;
    (void)orb_svc_table()->tz_offset(s->app, (time_t)t, &off);
    m3ApiReturn(off);
}

/* logging */

m3ApiRawFunction(imp_log)                    /* void log(const char *line) */
{
    CALLER();
    GET_STR(line);
    if (line) ESP_LOGI(TAG, "%s: %s", s->app->slug ? s->app->slug : "?", line);
    m3ApiSuccess();
}

/* settings */

m3ApiRawFunction(imp_cfg_get)                /* i32 cfg_get(const char *id, i32 *out) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    GET_STR(id);
    m3ApiGetArgMem(int32_t *, out);
    m3ApiCheckMem(out, 4);
    if (!orb_grant_ok(s->app, CAP_CONFIG)) m3ApiReturn(ESP_ERR_NOT_ALLOWED);
    const int i = mirror_find(s, id, false);
    if (i < 0) m3ApiReturn(ESP_ERR_NOT_FOUND);
    m3ApiWriteMem32(out, s->cfg[i].v);
    m3ApiReturn(ESP_OK);
}

m3ApiRawFunction(imp_cfg_set)                /* i32 cfg_set(const char *id, i32 v) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    GET_STR(id);
    m3ApiGetArg(int32_t, v);
    if (!orb_grant_ok(s->app, CAP_CONFIG)) m3ApiReturn(ESP_ERR_NOT_ALLOWED);
    const int i = mirror_find(s, id, false);
    if (i < 0) m3ApiReturn(ESP_ERR_NOT_FOUND);
    const orb_setting_desc_t *d = &s->app->settings[i];
    if (d->type == ORB_SET_TOGGLE ? (v != 0 && v != 1) : (v < d->min || v > d->max))
        m3ApiReturn(ESP_ERR_INVALID_ARG);         /* the broker's own refusal, early */
    if (s->cfg[i].v == v) m3ApiReturn(ESP_OK);
    s->cfg[i].v = v;
    s->cfg_local++;
    m3ApiReturn(mirror_post(s, i, false, v, NULL));
}

m3ApiRawFunction(imp_cfg_get_str)            /* i32 cfg_get_str(id, char *buf, u32 cap) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    GET_STR(id);
    m3ApiGetArgMem(char *, buf);
    m3ApiGetArg(uint32_t, cap);
    if (!cap) m3ApiReturn(ESP_ERR_INVALID_ARG);
    m3ApiCheckMem(buf, cap);
    if (!orb_grant_ok(s->app, CAP_CONFIG)) m3ApiReturn(ESP_ERR_NOT_ALLOWED);
    const int i = mirror_find(s, id, true);
    if (i < 0) m3ApiReturn(ESP_ERR_NOT_FOUND);
    if (strlen(s->cfg[i].str) >= cap) m3ApiReturn(ESP_ERR_INVALID_SIZE);
    memcpy(buf, s->cfg[i].str, strlen(s->cfg[i].str) + 1);
    m3ApiReturn(ESP_OK);
}

m3ApiRawFunction(imp_cfg_set_str)            /* i32 cfg_set_str(id, const char *v) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    GET_STR(id);
    GET_STR(v);
    if (!v) m3ApiReturn(ESP_ERR_INVALID_ARG);
    if (!orb_grant_ok(s->app, CAP_CONFIG)) m3ApiReturn(ESP_ERR_NOT_ALLOWED);
    const int i = mirror_find(s, id, true);
    if (i < 0) m3ApiReturn(ESP_ERR_NOT_FOUND);
    if (strlen(v) >= sizeof s->cfg[i].str) m3ApiReturn(ESP_ERR_INVALID_SIZE);
    if (!strcmp(s->cfg[i].str, v)) m3ApiReturn(ESP_OK);
    snprintf(s->cfg[i].str, sizeof s->cfg[i].str, "%s", v);
    s->cfg_local++;
    m3ApiReturn(mirror_post(s, i, true, 0, v));
}

m3ApiRawFunction(imp_cfg_gen)
{
    m3ApiReturnType(uint32_t);
    CALLER();
    m3ApiReturn(s->cfg_local);
}

/* the beat */

static void beat_cb(lv_timer_t *t);

/* The broker owns the decision (the manifest floor, the UI cap); the shim owns the
 * timer that delivers it, armed only while the app is on the glass. */
static void beat_apply(wasm_slot_t *s)
{
    if (!s->beat_ms || !s->on_glass) {
        if (s->beat) lv_timer_pause(s->beat);
        return;
    }
    if (!s->beat) s->beat = lv_timer_create(beat_cb, s->beat_ms, s);
    if (!s->beat) return;
    lv_timer_set_period(s->beat, s->beat_ms);
    lv_timer_resume(s->beat);
}

m3ApiRawFunction(imp_set_beat)               /* i32 set_beat(u32 period_ms) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(uint32_t, period);
    const esp_err_t e = orb_svc_table()->set_beat(s->app, period);
    if (e == ESP_OK) { s->beat_ms = period; beat_apply(s); }
    m3ApiReturn(e);
}

m3ApiRawFunction(imp_burst)                  /* void burst(u32 ms) */
{
    CALLER();
    m3ApiGetArg(uint32_t, ms);
    if (orb_grant_ok(s->app, CAP_UI) && s->on_glass) orb_sched_burst(ms > 5000 ? 5000 : ms);
    m3ApiSuccess();
}

/* widgets and canvas: CAP_UI, which is free and cannot be revoked, but is counted */

#define UI_GATE() if (!orb_grant_ok(s->app, CAP_UI)) m3ApiSuccess()

m3ApiRawFunction(imp_ui_create)              /* i32 ui_create(i32 kind, i32 parent) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, kind);
    m3ApiGetArg(int32_t, parent);
    if (!orb_grant_ok(s->app, CAP_UI)) m3ApiReturn(0);
    m3ApiReturn(orb_ui_create(slot_index(s), kind, parent));
}

m3ApiRawFunction(imp_ui_set)                 /* void ui_set(i32 h, i32 prop, i32 v) */
{
    CALLER();
    m3ApiGetArg(int32_t, h);
    m3ApiGetArg(int32_t, prop);
    m3ApiGetArg(int32_t, v);
    UI_GATE();
    orb_ui_set(slot_index(s), h, prop, v);
    m3ApiSuccess();
}

m3ApiRawFunction(imp_ui_text)                /* void ui_text(i32 h, const char *s) */
{
    CALLER();
    m3ApiGetArg(int32_t, h);
    GET_STR(text);
    UI_GATE();
    orb_ui_text(slot_index(s), h, text);
    m3ApiSuccess();
}

m3ApiRawFunction(imp_ui_align)               /* void ui_align(i32 h, i32 al, i32 x, i32 y) */
{
    CALLER();
    m3ApiGetArg(int32_t, h);
    m3ApiGetArg(int32_t, al);
    m3ApiGetArg(int32_t, x);
    m3ApiGetArg(int32_t, y);
    UI_GATE();
    orb_ui_align(slot_index(s), h, al, x, y);
    m3ApiSuccess();
}

m3ApiRawFunction(imp_ui_refresh)
{
    CALLER();
    UI_GATE();
    orb_ui_refresh(slot_index(s));
    m3ApiSuccess();
}

m3ApiRawFunction(imp_cv_create)              /* i32 cv_create(i32 parent, i32 w, i32 h) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, parent);
    m3ApiGetArg(int32_t, w);
    m3ApiGetArg(int32_t, h);
    if (!orb_grant_ok(s->app, CAP_UI)) m3ApiReturn(0);
    m3ApiReturn(orb_ui_cv_create(slot_index(s), parent, w, h));
}

m3ApiRawFunction(imp_cv_fill)                /* void cv_fill(i32 h, u32 rgb) */
{
    CALLER();
    m3ApiGetArg(int32_t, h);
    m3ApiGetArg(uint32_t, rgb);
    UI_GATE();
    orb_ui_cv_fill(slot_index(s), h, rgb);
    m3ApiSuccess();
}

m3ApiRawFunction(imp_cv_pixel)               /* void cv_pixel(i32 h, i32 x, i32 y, u32 rgb) */
{
    CALLER();
    m3ApiGetArg(int32_t, h);
    m3ApiGetArg(int32_t, x);
    m3ApiGetArg(int32_t, y);
    m3ApiGetArg(uint32_t, rgb);
    UI_GATE();
    orb_ui_cv_pixel(slot_index(s), h, x, y, rgb);
    m3ApiSuccess();
}

static bool live_tgt_of(const wasm_slot_t *s, int32_t cv, orb_ui_tgt_t *t);   /* below */
static bool stage_on(const wasm_slot_t *s);                                  /* below */
/* OS v1.2.38 (radar-plan §6.27): a layer's back copy, drawn by the live worker in order */
#define ORB_CV_BACK0 (-17)
#define CV_IS_BACK(cv) ((cv) <= ORB_CV_BACK0 && (cv) > ORB_CV_BACK0 - STAGE_LIVE_N)
#define CV_BACK_LAYER(cv) (ORB_CV_BACK0 - (cv))

m3ApiRawFunction(imp_cv_ring)                /* void cv_ring(h, cx, cy, r, rgb) */
{
    CALLER();
    m3ApiGetArg(int32_t, h);
    m3ApiGetArg(int32_t, cx);
    m3ApiGetArg(int32_t, cy);
    m3ApiGetArg(int32_t, r);
    m3ApiGetArg(uint32_t, rgb);
    UI_GATE();
    orb_ui_tgt_t t;
    if (CV_IS_BACK(h)) {                     /* OS v1.2.38: queued onto the layer's back copy */
        if (stage_on(s) && r >= 0) {
            lw_job_t j = { .op = LW_RING, .layer = (uint8_t)CV_BACK_LAYER(h), .argb = rgb, .a = { cx, cy, r } };
            (void)orb_live_work_post(&j);
        }
        m3ApiSuccess();
    }
    if (h < 0) {                             /* OS v1.2.33: onto a live layer (ORB_CV_LIVE0/1) */
        if (live_tgt_of(s, h, &t) && r >= 0) {
            orb_ui_tgt_ring(&t, cx, cy, r, rgb);
            stage_live_damage(cx - r, cy - r, 2 * r + 1, 2 * r + 1);
        }
        m3ApiSuccess();
    }
    orb_ui_cv_ring(slot_index(s), h, cx, cy, r, rgb);
    m3ApiSuccess();
}

m3ApiRawFunction(imp_cv_disc)                /* void cv_disc(h, cx, cy, r, rgb) */
{
    CALLER();
    m3ApiGetArg(int32_t, h);
    m3ApiGetArg(int32_t, cx);
    m3ApiGetArg(int32_t, cy);
    m3ApiGetArg(int32_t, r);
    m3ApiGetArg(uint32_t, rgb);
    UI_GATE();
    orb_ui_cv_disc(slot_index(s), h, cx, cy, r, rgb);
    m3ApiSuccess();
}

m3ApiRawFunction(imp_cv_line)                /* void cv_line(h, x0, y0, x1, y1, rgb) */
{
    CALLER();
    m3ApiGetArg(int32_t, h);
    m3ApiGetArg(int32_t, x0);
    m3ApiGetArg(int32_t, y0);
    m3ApiGetArg(int32_t, x1);
    m3ApiGetArg(int32_t, y1);
    m3ApiGetArg(uint32_t, rgb);
    UI_GATE();
    orb_ui_tgt_t t;
    if (CV_IS_BACK(h)) {                     /* OS v1.2.38: queued onto the layer's back copy */
        if (stage_on(s)) {
            lw_job_t j = { .op = LW_LINE, .layer = (uint8_t)CV_BACK_LAYER(h), .argb = rgb, .a = { x0, y0, x1, y1 } };
            (void)orb_live_work_post(&j);
        }
        m3ApiSuccess();
    }
    if (h < 0) {                             /* OS v1.2.32: onto a live layer (ORB_CV_LIVE0/1) */
        if (live_tgt_of(s, h, &t)) {
            orb_ui_tgt_line(&t, x0, y0, x1, y1, rgb);
            const int32_t lx = x0 < x1 ? x0 : x1, ly = y0 < y1 ? y0 : y1;
            stage_live_damage(lx, ly, abs(x1 - x0) + 2, abs(y1 - y0) + 2);
        }
        m3ApiSuccess();
    }
    orb_ui_cv_line(slot_index(s), h, x0, y0, x1, y1, rgb);
    m3ApiSuccess();
}

m3ApiRawFunction(imp_cv_text)                /* void cv_text(h, x, y, w, font, rgb, s) */
{
    CALLER();
    m3ApiGetArg(int32_t, h);
    m3ApiGetArg(int32_t, x);
    m3ApiGetArg(int32_t, y);
    m3ApiGetArg(int32_t, w);
    m3ApiGetArg(int32_t, font);
    m3ApiGetArg(uint32_t, rgb);
    GET_STR(text);
    UI_GATE();
    orb_ui_cv_text(slot_index(s), h, x, y, w, font, rgb, text);
    m3ApiSuccess();
}

m3ApiRawFunction(imp_cv_flush)               /* void cv_flush(i32 h) */
{
    CALLER();
    m3ApiGetArg(int32_t, h);
    UI_GATE();
    orb_ui_cv_flush(slot_index(s), h);
    m3ApiSuccess();
}

m3ApiRawFunction(imp_armed)                  /* void armed(i32 armed) */
{
    CALLER();
    m3ApiGetArg(int32_t, armed);
    s->armed = armed != 0;
    m3ApiSuccess();
}

m3ApiRawFunction(imp_knob_dial)              /* void knob_dial(void) */
{
    CALLER();
    s->dial = true;
    m3ApiSuccess();
}

/* sound, location, power: the broker's own gates (CAP_SOUND, CAP_LOCATION, CAP_POWER) */

m3ApiRawFunction(imp_sound_play)             /* i32 sound_play(u32 slot, u32 flags, u32 delay) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(uint32_t, slot);
    m3ApiGetArg(uint32_t, flags);
    m3ApiGetArg(uint32_t, delay);
    m3ApiReturn(orb_svc_table()->sound_play(s->app, (uint16_t)slot, flags, delay));
}

/* the ring (cap "ring"; ring-design §2, §5). One record by pointer, like map_open: the
 * guest's offset is checked before it is copied, so a wild pointer is a C2 trap, never a
 * read of OS memory. The cap gate answers the SAME refusal the other caps use and drops
 * this app's row (design §5), so an app that reached past its declaration or whose ring
 * the owner revoked cannot leave a ring standing. The pure ring_set/ring_clear drive the
 * glue's PSRAM table directly; the service stamps it, the copy arc winning the rim (§8). */
m3ApiRawFunction(imp_ring_set)             /* i32 ring_set(const orb_ring_t *r) — 16 B, sig i(i) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(uint32_t, r_off);
    if (!r_off) m3ApiReturn(ESP_ERR_INVALID_ARG);         /* orb_ring_set(NULL): the OS's arg error */
    const uint8_t *p = m3ApiOffsetToPtr(r_off);
    m3ApiCheckMem(p, 16);
    if (!orb_grant_ok(s->app, CAP_RING)) {
        orb_ring_drop(slot_index(s));
        m3ApiReturn(ESP_ERR_NOT_ALLOWED);
    }
    orb_ring_rec rec;
    memcpy(&rec, p, sizeof rec);
    ring_set(orb_ring_tbl, orb_ring_owner, orb_ring_seq, ORB_APP_CAP,
             slot_index(s), &rec, esp_timer_get_time());
    m3ApiReturn(ESP_OK);
}

m3ApiRawFunction(imp_ring_clear)           /* i32 ring_clear(void), sig i() */
{
    m3ApiReturnType(int32_t);
    CALLER();
    if (!orb_grant_ok(s->app, CAP_RING)) {                /* the refusal drops the record too */
        orb_ring_drop(slot_index(s));
        m3ApiReturn(ESP_ERR_NOT_ALLOWED);
    }
    ring_clear(orb_ring_tbl, orb_ring_owner, ORB_APP_CAP, slot_index(s));   /* the next surfaces */
    m3ApiReturn(ESP_OK);
}

/* the lent press (cap "press"; plan §64.13, alerts-design §3.1). A guest that did not
 * declare the cap gets the SAME refusal every gated import answers — orb_grant_ok records
 * it, and this app's claim (should it ever have held one) is dropped so a stripped cap
 * leaves no standing lend — and returns 0, exactly as the design rules. A claimant reads
 * its queue from orb_service: orb_press_claim(on) asserts or releases the claim, and the
 * polled orb_press_lent() answers how many plain presses the OS has queued for it. */
m3ApiRawFunction(imp_press_claim)           /* i32 press_claim(int32_t on), sig i(i) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, on);
    if (!orb_grant_ok(s->app, CAP_PRESS)) {                 /* the refusal drops the claim too */
        orb_press_drop(slot_index(s));
        m3ApiReturn(0);
    }
    m3ApiReturn(orb_press_claim(slot_index(s), on ? 1 : 0));
}

m3ApiRawFunction(imp_press_lent)            /* i32 press_lent(void), sig i() */
{
    m3ApiReturnType(int32_t);
    CALLER();
    if (!orb_grant_ok(s->app, CAP_PRESS)) {
        orb_press_drop(slot_index(s));
        m3ApiReturn(0);
    }
    m3ApiReturn(orb_press_lent(slot_index(s)));
}

m3ApiRawFunction(imp_sound_stop)           /* void sound_stop(i32 h) */
{
    CALLER();
    m3ApiGetArg(int32_t, h);
    orb_svc_table()->sound_stop(s->app, h);
    m3ApiSuccess();
}

m3ApiRawFunction(imp_sound_active)           /* i32 sound_active(i32 h) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, h);
    m3ApiReturn(orb_svc_table()->sound_active(s->app, h) ? 1 : 0);
}

m3ApiRawFunction(imp_home)                   /* i32 home(orb_home_t *out) — 52 B */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArgMem(uint8_t *, out);
    m3ApiCheckMem(out, 52);
    orb_svc_home_t h;
    const esp_err_t e = orb_svc_table()->home(s->app, &h);
    if (e == ESP_OK) {
        m3ApiWriteMem32(out + 0, (uint32_t)h.lat_e6);
        m3ApiWriteMem32(out + 4, (uint32_t)h.lon_e6);
        m3ApiWriteMem32(out + 8, h.gen);
        memcpy(out + 12, h.place, 40);
        out[12 + 39] = 0;
    }
    m3ApiReturn(e);
}

/* radar-plan §2.1: the three places beside home, in home's 52 B record. */
m3ApiRawFunction(imp_place)                  /* i32 place(u32 i, orb_place_t *out) — 52 B */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(uint32_t, i);
    m3ApiGetArgMem(uint8_t *, out);
    m3ApiCheckMem(out, 52);
    orb_svc_home_t h;
    const esp_err_t e = orb_svc_table()->place(s->app, i > 2 ? -1 : (int)i, &h);
    if (e == ESP_OK) {
        m3ApiWriteMem32(out + 0, (uint32_t)h.lat_e6);
        m3ApiWriteMem32(out + 4, (uint32_t)h.lon_e6);
        m3ApiWriteMem32(out + 8, h.gen);
        memcpy(out + 12, h.place, 40);
        out[12 + 39] = 0;
    }
    m3ApiReturn(e);
}

/* A place's zone at t (owner, 2026-11-08), in the SDK's 48 B orb_place_zone_t. */
m3ApiRawFunction(imp_place_zone)             /* i32 place_zone(u32 i, i64 t, orb_place_zone_t *out) — 48 B */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(uint32_t, i);
    m3ApiGetArg(int64_t, t);
    m3ApiGetArgMem(uint8_t *, out);
    m3ApiCheckMem(out, 48);
    orb_svc_zone_t z;
    const esp_err_t e = orb_svc_table()->place_zone(s->app, i > 2 ? -1 : (int)i, t, &z);
    if (e == ESP_OK) {
        m3ApiWriteMem32(out + 0, (uint32_t)z.offset_min);
        m3ApiWriteMem32(out + 4, (uint32_t)z.dst);
        memcpy(out + 8, z.zone, 40);
        out[8 + 39] = 0;
    }
    m3ApiReturn(e);
}

m3ApiRawFunction(imp_places_gen)
{
    m3ApiReturnType(uint32_t);
    CALLER();
    m3ApiReturn(orb_places_gen());
}

m3ApiRawFunction(imp_home_gen)
{
    m3ApiReturnType(uint32_t);
    CALLER();
    m3ApiReturn(orb_home_gen());
}

/* weather-plan §2.1: the orb's units, free (a unit is not sensitive). The record is
 * orb.h's orb_units_t: temp, speed, dist, a pad byte, then the gen word — 8 B. */
m3ApiRawFunction(imp_units)                  /* i32 units(orb_units_t *out) — 8 B */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArgMem(uint8_t *, out);
    m3ApiCheckMem(out, 8);
    orb_units_t u;
    orb_units_get(&u);
    out[0] = u.temp;
    out[1] = u.speed;
    out[2] = u.dist;
    out[3] = u.time;                         /* OS v1.2.16: the byte that was padding */
    m3ApiWriteMem32(out + 4, orb_units_gen());
    m3ApiReturn(ESP_OK);
}

m3ApiRawFunction(imp_units_pressure)         /* i32 units_pressure() — OS v1.2.17 */
{
    m3ApiReturnType(int32_t);
    CALLER();
    orb_units_t u;
    orb_units_get(&u);
    m3ApiReturn(u.pressure);
}

m3ApiRawFunction(imp_units_gen)
{
    m3ApiReturnType(uint32_t);
    CALLER();
    m3ApiReturn(orb_units_gen());
}

m3ApiRawFunction(imp_power_request)          /* i32 power_request(u32 timeout_s, i32 hold) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(uint32_t, timeout_s);
    m3ApiGetArg(int32_t, hold);
    m3ApiReturn(orb_svc_table()->power_request(s->app, timeout_s, hold != 0));
}

/* §64.6 orb_wake: a one-shot wake of a dimmed glass, an app off the glass lighting it
 * for a glance. The clock is the same uptime-ms count idle_dim decides on; the
 * once-a-minute record is the row's own wake_ms, stamped here (never in the broker) and
 * only when the ask lights the glass, so a refusal — no cap, quiet hours, the owner's
 * display off, or too soon — leaves the minute untouched and the next ask is judged
 * against the last wake that actually happened. slot_release zeroes it with the row. */
m3ApiRawFunction(imp_wake)                   /* i32 wake(u32 seconds) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(uint32_t, seconds);
    const uint32_t now = (uint32_t)(esp_timer_get_time() / 1000);
    const esp_err_t e = orb_svc_table()->wake(s->app, seconds, now, s->wake_ms);
    if (e == ESP_OK) s->wake_ms = now;
    m3ApiReturn(e);
}

/* network: CAP_NET, the broker's own gate word (the broker's http_get entry is the
 * synchronous shape this asynchronous one replaces for a guest) */

#define NET_GATE(fail) if (!orb_grant_ok(s->app, CAP_NET)) m3ApiReturn(fail)

/* i32 net_request(u32 method, url, headers, body, u32 body_len, const char *cred) */
m3ApiRawFunction(imp_net_request)
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(uint32_t, method);
    GET_STR(url);
    GET_STR(headers);
    m3ApiGetArgMem(const uint8_t *, body);
    m3ApiGetArg(uint32_t, body_len);
    GET_STR(cred);
    if (body_len) m3ApiCheckMem(body, body_len);
    NET_GATE(ESP_ERR_NOT_ALLOWED);
    m3ApiReturn(orb_app_net_request(slot_index(s), s->app, method, url, headers,
                                    body_len ? body : NULL, body_len, cred));
}

m3ApiRawFunction(imp_net_header)     /* i32 net_header(const char *name, char *buf, u32 cap) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    GET_STR(name);
    m3ApiGetArgMem(char *, buf);
    m3ApiGetArg(uint32_t, cap);
    if (!cap || !name) m3ApiReturn(-1);
    m3ApiCheckMem(buf, cap);
    NET_GATE(-1);
    m3ApiReturn(orb_app_net_header(slot_index(s), name, buf, cap));
}

/* JSON (D51): free — the reader parses bytes the app already holds or fetched. The
 * token crosses verbatim (apps/sdk/orb.h's orb_json_tok_t, asserted the same size). */
_Static_assert(sizeof(orb_json_tok_t) == 152, "orb_json_tok_t's layout is the guest ABI");

m3ApiRawFunction(imp_json_begin)     /* i32 json_begin(const void *buf, u32 len): NULL = net body */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArgMem(const uint8_t *, buf);
    m3ApiGetArg(uint32_t, len);
    const bool body = m3ApiIsNullPtr(buf);
    if (!body && len) m3ApiCheckMem(buf, len);
    m3ApiReturn(orb_app_json_begin(slot_index(s), body ? NULL : buf, len));
}

m3ApiRawFunction(imp_json_next)      /* i32 json_next(orb_json_tok_t *out) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArgMem(uint8_t *, out);
    m3ApiCheckMem(out, sizeof(orb_json_tok_t));
    orb_json_tok_t t;
    const int32_t r = orb_app_json_next(slot_index(s), &t);
    memcpy(out, &t, sizeof t);
    m3ApiReturn(r);
}

m3ApiRawFunction(imp_json_skip)
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiReturn(orb_app_json_skip(slot_index(s)));
}

m3ApiRawFunction(imp_net_info)       /* i32 net_info(orb_net_info_t *out) — 24 B */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArgMem(uint32_t *, out);
    m3ApiCheckMem(out, sizeof(orb_app_net_info_t));
    NET_GATE(ESP_ERR_NOT_ALLOWED);
    orb_app_net_info_t i;
    orb_app_net_info(slot_index(s), &i);
    memcpy(out, &i, sizeof i);                 /* six 32-bit words, both sides LE */
    m3ApiReturn(ESP_OK);
}

m3ApiRawFunction(imp_net_read)       /* i32 net_read(u32 off, void *buf, u32 cap) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(uint32_t, off);
    m3ApiGetArgMem(uint8_t *, buf);
    m3ApiGetArg(uint32_t, cap);
    m3ApiCheckMem(buf, cap);
    NET_GATE(0);
    m3ApiReturn((int32_t)orb_app_net_read(slot_index(s), off, buf, cap));
}

m3ApiRawFunction(imp_net_free)
{
    CALLER();
    orb_app_net_free(slot_index(s));
    m3ApiSuccess();
}

/* ---- radar-plan §2.3: kept bodies (cap net) and the indexed-PNG draw (free) ---------- */

m3ApiRawFunction(imp_net_keep)                /* i32 net_keep(u32 slot) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(uint32_t, i);
    NET_GATE(ESP_ERR_NOT_ALLOWED);
    if (i >= ORB_BLOB_N) m3ApiReturn(ESP_ERR_INVALID_ARG);
    orb_app_net_info_t ni;
    orb_app_net_info(slot_index(s), &ni);
    uint32_t held = 0;
    (void)orb_blob_get(slot_index(s), (int)i, &held);
    /* Refused past the budget with the body left where it is: the app frees an old one. */
    if (orb_blob_used(slot_index(s)) - held + ni.len > ORB_BLOB_BUDGET) m3ApiReturn(ESP_ERR_NO_MEM);
    uint32_t len = 0;
    uint8_t *b = orb_app_net_take(slot_index(s), &len);
    if (!b) m3ApiReturn(ESP_ERR_INVALID_STATE);
    /* §6.21: kept in the glass region (bodies that come and go every few minutes, in the
     * sizes radar frames are, cut the general heap up); the network's copy goes at once */
    uint8_t *g = orb_glass_owns(b) ? NULL : orb_glass_alloc_only(len);   /* landed there: kept */
    if (g) { memcpy(g, b, len); heap_caps_free(b); b = g; }
    const esp_err_t e = orb_blob_put(slot_index(s), (int)i, b, len);
    if (e != ESP_OK) orb_glass_free(b);
    m3ApiReturn(e);
}

m3ApiRawFunction(imp_blob_len)                /* u32 blob_len(u32 slot) */
{
    m3ApiReturnType(uint32_t);
    CALLER();
    m3ApiGetArg(uint32_t, i);
    m3ApiReturn(orb_blob_len(slot_index(s), (int)i));   /* radar-plan §7: on the card too */
}

/* radar-plan §7.8 (OS v1.6.1): the frame period the app's sweep is paced to (0) and its
 * theme's own (1), ms. */
m3ApiRawFunction(imp_frame_ms)                /* u32 frame_ms(i32 which) */
{
    m3ApiReturnType(uint32_t);
    CALLER();
    m3ApiGetArg(int32_t, which);
    (void)s;
    m3ApiReturn(orb_sched_frame_ms(which ? 1 : 0));
}

/* radar-plan §7 (OS v1.6.1): a kept body parked on the card, loaded back, and its tier. */
m3ApiRawFunction(imp_blob_park)               /* i32 blob_park(u32 slot) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(uint32_t, i);
    m3ApiReturn(orb_blob_park(slot_index(s), (int)i));
}

m3ApiRawFunction(imp_blob_load)               /* i32 blob_load(u32 slot) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(uint32_t, i);
    m3ApiReturn(orb_blob_load(slot_index(s), (int)i));
}

m3ApiRawFunction(imp_blob_state)              /* i32 blob_state(u32 slot) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(uint32_t, i);
    m3ApiReturn(orb_blob_state(slot_index(s), (int)i));
}

m3ApiRawFunction(imp_blob_free)               /* void blob_free(u32 slot) */
{
    CALLER();
    m3ApiGetArg(uint32_t, i);
    orb_blob_free(slot_index(s), (int)i);
    m3ApiSuccess();
}

/* radar-plan §2.9: the canvas handles that name the stage's live layers, -1 for layer 0
 * and -2 for layer 1, for the app the stage is bound to (STAGE_ON, below); anyone else's
 * draw onto them is refused. */
#define ORB_CV_LIVE0 (-1)
#define CV_IS_LIVE(cv) ((cv) <= ORB_CV_LIVE0 && (cv) > ORB_CV_LIVE0 - STAGE_LIVE_N)
static bool stage_on(const wasm_slot_t *s);
static bool live_tgt(const wasm_slot_t *s, int32_t cv, orb_ui_tgt_t *t)
{
    /* radar-plan §7.9: an indexed layer's palette, held for the draw that asked (LVGL task) */
    static orb_ui_pal_t pal[STAGE_LIVE_N];
    const int l = ORB_CV_LIVE0 - cv;
    return stage_on(s) && l >= 0 && l < STAGE_LIVE_N && stage_live_tgt(l, t, &pal[l]);
}
static bool live_tgt_of(const wasm_slot_t *s, int32_t cv, orb_ui_tgt_t *t)
{
    return CV_IS_LIVE(cv) && live_tgt(s, cv, t);
}

/* i32 cv_png8(i32 cv, const orb_png_draw_t *d): d is slot, sx, sy, dx, dy, w, h, scale,
 * then a pointer to 256 ARGB words in the app's memory (36 B). */
m3ApiRawFunction(imp_cv_png8)
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, h);
    m3ApiGetArgMem(const uint8_t *, d);
    m3ApiCheckMem(d, 36);
    if (!orb_grant_ok(s->app, CAP_UI)) m3ApiReturn(ESP_ERR_NOT_ALLOWED);
    uint32_t v[9];
    for (int k = 0; k < 9; k++) v[k] = m3ApiReadMem32(d + 4 * k);
    const uint32_t *pal = (const uint32_t *)m3ApiOffsetToPtr(v[8]);
    m3ApiCheckMem(pal, 1024);
    uint32_t len = 0;
    const uint8_t *png = orb_blob_get(slot_index(s), (int)v[0], &len);
    if (!png) m3ApiReturn(ESP_ERR_NOT_FOUND);
    if (CV_IS_BACK(h)) {                     /* OS v1.2.38: decoded on the live worker, off the frame */
        if (!stage_on(s)) m3ApiReturn(ESP_ERR_INVALID_STATE);
        /* the job's own copies: a fetch may replace the body, and the app's palette is its memory */
        lw_job_t j = { .op = LW_PNG8, .layer = (uint8_t)CV_BACK_LAYER(h), .len = len,
                       .a = { (int32_t)v[1], (int32_t)v[2], (int32_t)v[3], (int32_t)v[4], (int32_t)v[5], (int32_t)v[6], (int32_t)v[7] } };
        j.png = heap_caps_malloc(len, MALLOC_CAP_SPIRAM);
        j.pal = heap_caps_malloc(1024, MALLOC_CAP_SPIRAM);
        if (!j.png || !j.pal) { heap_caps_free(j.png); heap_caps_free(j.pal); m3ApiReturn(ESP_ERR_NO_MEM); }
        memcpy(j.png, png, len);
        memcpy(j.pal, pal, 1024);
        m3ApiReturn(orb_live_work_post(&j));
    }
    if (CV_IS_LIVE(h)) {
        orb_ui_tgt_t t;
        if (!live_tgt(s, h, &t)) m3ApiReturn(ESP_ERR_INVALID_STATE);
        const int32_t r = orb_ui_tgt_png8(&t, png, len, (int32_t)v[1], (int32_t)v[2], (int32_t)v[3],
                                          (int32_t)v[4], (int32_t)v[5], (int32_t)v[6], (int32_t)v[7], pal);
        stage_live_damage((int32_t)v[3], (int32_t)v[4], (int32_t)v[5], (int32_t)v[6]);
        m3ApiReturn(r);
    }
    m3ApiReturn(orb_ui_cv_png8(slot_index(s), h, png, len, (int32_t)v[1], (int32_t)v[2], (int32_t)v[3],
                               (int32_t)v[4], (int32_t)v[5], (int32_t)v[6], (int32_t)v[7], pal));
}

/* ---- radar-plan §2.4: the OS maps, cap location ------------------------------------- */

#define MAP_GATE(fail) if (!orb_grant_ok(s->app, CAP_LOCATION)) m3ApiReturn(fail)

/* gal2-4 (gallery-plan G2, design §6): the photos gate. MAP_GATE's shape plus the ring's
 * rule (imp_ring_set below): a refusal drops the standing thing, so an app whose `photos`
 * the owner revoked cannot leave a plane pair holding 868 KB of the glass. The braces are
 * why it is not a one-statement macro — it carries the drop AND the return. Release on a
 * slot with no pair is a no-op, so this is safe as the first line of every photo import. */
#define PHOTO_GATE(fail) if (!orb_grant_ok(s->app, CAP_PHOTOS)) { \
    orb_photos_release(slot_index(s)); m3ApiReturn(fail); }

m3ApiRawFunction(imp_map_open)                /* i32 map_open(u32 place, const orb_map_view_t *v) — 44 B */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(uint32_t, place);
    m3ApiGetArgMem(const uint8_t *, v);
    m3ApiCheckMem(v, 44);
    MAP_GATE(ORB_MAP_ABSENT);
    /* owner, 2026-11-09: an app off the glass draws nothing, and a map render reads the card */
    if (!s->on_glass) m3ApiReturn(ORB_MAP_OFF_GLASS);
    orb_map_req_t r;
    memcpy(&r, v, sizeof r);
    m3ApiReturn(orb_map_open(slot_index(s), (int)place, &r));
}

m3ApiRawFunction(imp_map_ready)               /* i32 map_ready(i32 h) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, h);
    MAP_GATE(ORB_MAP_ABSENT);
    m3ApiReturn(orb_map_ready(slot_index(s), h));
}

m3ApiRawFunction(imp_map_draw)                /* i32 map_draw(i32 cv, i32 h, const u32 pal[16], i32 dx, i32 dy) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, cv);
    m3ApiGetArg(int32_t, h);
    m3ApiGetArgMem(const uint32_t *, pal);
    m3ApiGetArg(int32_t, dx);
    m3ApiGetArg(int32_t, dy);
    m3ApiCheckMem(pal, 64);
    MAP_GATE(ORB_MAP_ABSENT);
    const uint8_t *ras = orb_map_raster_of(slot_index(s), h);
    if (!ras) m3ApiReturn(orb_map_ready(slot_index(s), h));
    uint32_t p[16];
    memcpy(p, pal, sizeof p);
    if (CV_IS_LIVE(cv)) {
        orb_ui_tgt_t t;
        if (!live_tgt(s, cv, &t)) m3ApiReturn(ORB_MAP_ABSENT);
        orb_ui_tgt_roles(&t, ras, p, dx, dy);
        stage_live_damage(dx, dy, ORB_MAP_W, ORB_MAP_W);
        orb_map_credit_drawn(s->app);
        m3ApiReturn(ORB_MAP_READY);
    }
    orb_ui_cv_roles(slot_index(s), cv, ras, p, dx, dy);
    orb_map_credit_drawn(s->app);
    m3ApiReturn(ORB_MAP_READY);
}

m3ApiRawFunction(imp_map_mark)                /* i32 map_mark(i32 h, u32 i, orb_map_mark_t *out) — 30 B */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, h);
    m3ApiGetArg(uint32_t, i);
    m3ApiGetArgMem(uint8_t *, out);
    m3ApiCheckMem(out, 30);
    MAP_GATE(ORB_MAP_ABSENT);
    orb_map_markrec_t m;
    const int32_t r = orb_map_mark(slot_index(s), h, (int)i, &m);
    if (r == ORB_MAP_READY) {
        memcpy(out, &m.x, 2);
        memcpy(out + 2, &m.y, 2);
        out[4] = m.kind;
        out[5] = m.rank;
        memcpy(out + 6, m.name, 24);
        out[29] = 0;
    }
    m3ApiReturn(r);
}

m3ApiRawFunction(imp_map_project)             /* i32 map_project(i32 h, i32 lat_e6, i32 lon_e6, i32 *x, i32 *y) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, h);
    m3ApiGetArg(int32_t, lat);
    m3ApiGetArg(int32_t, lon);
    m3ApiGetArgMem(uint8_t *, px);
    m3ApiGetArgMem(uint8_t *, py);
    m3ApiCheckMem(px, 4);
    m3ApiCheckMem(py, 4);
    MAP_GATE(ORB_MAP_ABSENT);
    int32_t x = 0, y = 0;
    const int32_t r = orb_map_project(slot_index(s), h, lat, lon, &x, &y);
    m3ApiWriteMem32(px, (uint32_t)x);
    m3ApiWriteMem32(py, (uint32_t)y);
    m3ApiReturn(r);
}

m3ApiRawFunction(imp_map_close)               /* void map_close(i32 h) */
{
    CALLER();
    m3ApiGetArg(int32_t, h);
    orb_map_close(slot_index(s), h);
    m3ApiSuccess();
}

m3ApiRawFunction(imp_maps_gen)                /* u32 maps_gen(void) */
{
    m3ApiReturnType(uint32_t);
    CALLER();
    m3ApiReturn(orb_maps_gen());
}

/* ---- gal2-4 (gallery-plan G2, design §3/§6): the gallery's photos, cap photos -------
 * Seven imports (gal6 adds photo_glance, gal7 photo_swap), i32s across the boundary and nothing else — at most
 * two arguments in (`nudge`), three for `swap`, one answer out, no m3ApiGetArgMem, no m3ApiCopyMemcpy, nothing
 * written back into the guest's memory: the whole linear-memory audit surface of this block is
 * the integers themselves, so a wild app pointer cannot reach the card. Each one is CALLER(),
 * PHOTO_GATE (which drops the app's planes on a refusal, like the ring), and ONE service
 * call: the answers, the bounds and the states are orb_photos.c's, never clamped or
 * translated here. photo_gen is the one call served straight from the G1 engine (design
 * §2: the name clash resolves without renaming either side). */

m3ApiRawFunction(imp_photo_count)             /* i32 photo_count(void) — ready to show, or <0 */
{
    m3ApiReturnType(int32_t);
    CALLER();
    PHOTO_GATE(ORB_PHOTOS_DENIED);
    m3ApiReturn(orb_photos_count(slot_index(s)));
}

m3ApiRawFunction(imp_photo_gen)               /* i32 photo_gen(void) — moves when the list moves */
{
    m3ApiReturnType(int32_t);
    CALLER();
    PHOTO_GATE(ORB_PHOTOS_DENIED);
    m3ApiReturn(orb_photos_gen(slot_index(s)));    /* §71.3: 0 unless this app owns the index */
}

m3ApiRawFunction(imp_photo_show)              /* i32 photo_show(i32 i) — queue ready-photo i */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, i);
    PHOTO_GATE(ORB_PHOTOS_DENIED);
    m3ApiReturn(orb_photos_show(slot_index(s), i));
}

m3ApiRawFunction(imp_photo_glance)            /* i32 photo_glance(i32 i) — quick look, sharp behind it */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, i);
    PHOTO_GATE(ORB_PHOTOS_DENIED);
    m3ApiReturn(orb_photos_glance(slot_index(s), i));
}

m3ApiRawFunction(imp_photo_swap)              /* i32 orb_photo_swap(i32 i, i32 kind, i32 ms) — the named transition (gal7 ruling 24) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, i);
    m3ApiGetArg(int32_t, kind);
    m3ApiGetArg(int32_t, ms);
    PHOTO_GATE(ORB_PHOTOS_DENIED);
    m3ApiReturn(orb_photos_swap(slot_index(s), i, kind, ms));
}

m3ApiRawFunction(imp_photo_ready)             /* i32 photo_ready(void) — the index on the glass */
{
    m3ApiReturnType(int32_t);
    CALLER();
    PHOTO_GATE(ORB_PHOTOS_DENIED);
    m3ApiReturn(orb_photos_ready(slot_index(s)));
}

m3ApiRawFunction(imp_photo_nudge)             /* i32 photo_nudge(i32 dx, i32 dy) — the drift (design §13.2) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, dx);
    m3ApiGetArg(int32_t, dy);
    PHOTO_GATE(ORB_PHOTOS_DENIED);
    m3ApiReturn(orb_photos_nudge(slot_index(s), dx, dy));
}

/* gal7-2 §2.3: the four album imports, same gate and same one-call shape. The
 * names are the card's facts served through the one shared selection; like the
 * photo thunks these clamp nothing and translate nothing — the answers, the
 * bounds and the states are orb_photos.c's. album_name copies through the
 * guest buffer under m3ApiCheckMem, and a cap under the name+1 is refused
 * there, before the name is ever looked up. */

m3ApiRawFunction(imp_album_count)             /* i32 album_count(void) — 1..16, or <0 */
{
    m3ApiReturnType(int32_t);
    CALLER();
    PHOTO_GATE(ORB_PHOTOS_DENIED);
    m3ApiReturn(orb_photos_album_count(slot_index(s)));
}

m3ApiRawFunction(imp_album_name)              /* i32 album_name(i32 i, char *buf, i32 cap) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, i);
    m3ApiGetArgMem(char *, buf);
    m3ApiGetArg(int32_t, cap);
    PHOTO_GATE(ORB_PHOTOS_DENIED);
    if (cap < 1) m3ApiReturn(ESP_ERR_INVALID_SIZE);
    m3ApiCheckMem(buf, (uint32_t)cap);
    m3ApiReturn(orb_photos_album_name(slot_index(s), i, buf, cap));
}

m3ApiRawFunction(imp_album_photos)            /* i32 album_photos(i32 i) — READY rows in album i */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, i);
    PHOTO_GATE(ORB_PHOTOS_DENIED);
    m3ApiReturn(orb_photos_album_photos(slot_index(s), i));
}

m3ApiRawFunction(imp_album_select)            /* i32 album_select(i32 i) — browse album i */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, i);
    PHOTO_GATE(ORB_PHOTOS_DENIED);
    m3ApiReturn(orb_photos_album_select(slot_index(s), i));
}

m3ApiRawFunction(imp_net_cred)       /* i32 net_cred(const char *id): 1 when that secret is set */
{
    m3ApiReturnType(int32_t);
    CALLER();
    GET_STR(id);
    m3ApiReturn(id && orb_app_cred_has(s->app, id) ? 1 : 0);
}

/* the stage (D50): it draws the live theme for the app that theme belongs to (a
 * theme is one app's, D48), and only that app may pose it; any other app that opens
 * it is told it holds no theme and draws its own face (D31). The stage itself was built, and is run
 * and parked, by the hooks below on the task's own stack; these only read the
 * theme's records, take the frame's poses and play the app's own sounds. */

/* theme-pool-plan P4: an app with a theme in the pool holds the stage only while it is
 * bound to it — while the app builds, and while it is on the glass. Unbound, every import
 * answers as the base face does, so an app ticking in the background can neither read
 * nor pose another app's rows. */
#define STAGE_ON(s) ((s)->stage && stage_bound((s)->app))
#define STAGE_GATE(fail) if (!STAGE_ON(s)) m3ApiReturn(fail)
static bool stage_on(const wasm_slot_t *s) { return STAGE_ON(s); }

/* radar-plan §2.9: i32 stage_live(i32 layer, i32 order, u32 argb) — a live layer at a
 * row's depth, filled; again at its depth, filled; order -1 frees it. */
m3ApiRawFunction(imp_stage_live)
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, layer);
    m3ApiGetArg(int32_t, order);
    m3ApiGetArg(uint32_t, argb);
    STAGE_GATE(ESP_ERR_INVALID_STATE);
    m3ApiReturn(stage_live_open(layer, order, argb));
}

/* radar-plan §6.19: i32 stage_live_merge(i32 on), i32 stage_live_copy(i32 dst, i32 src) */
/* radar-plan §7.9 (OS v1.6.1): i32 stage_live_format(i32 layer, i32 fmt): 0 colour and alpha,
 * 1 opaque colour, 2 indexed; the layer's picture cleared. */
m3ApiRawFunction(imp_stage_live_format)
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, layer);
    m3ApiGetArg(int32_t, fmt);
    STAGE_GATE(ESP_ERR_INVALID_STATE);
    if (layer < 0 || layer >= STAGE_LIVE_N) m3ApiReturn(ESP_ERR_INVALID_ARG);
    if (orb_live_work_pending(layer)) m3ApiReturn(ESP_ERR_INVALID_STATE);   /* the back is being drawn */
    stage_live_ahead_drop(-1);
    m3ApiReturn(stage_live_format(layer, fmt));
}

m3ApiRawFunction(imp_stage_live_merge)
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, on);
    STAGE_GATE(ESP_ERR_INVALID_STATE);
    m3ApiReturn(stage_live_merge(on != 0));
}

/* OS v1.2.38 (radar-plan §6.27): i32 stage_live_back(i32 layer, i32 src, u32 argb) — begin
 * the layer's next picture in its back copy: layer src's front copied in (src >= 0), or a
 * fill of argb. Draws to ORB_CV_BACK0 - layer follow, queued in order; refused while the
 * last one is still being drawn. */
m3ApiRawFunction(imp_stage_live_back)
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, layer);
    m3ApiGetArg(int32_t, src);
    m3ApiGetArg(uint32_t, argb);
    STAGE_GATE(ESP_ERR_INVALID_STATE);
    if (layer < 0 || layer >= STAGE_LIVE_N || src >= STAGE_LIVE_N) m3ApiReturn(ESP_ERR_INVALID_ARG);
    if (orb_live_work_pending(layer)) m3ApiReturn(ESP_ERR_INVALID_STATE);
    const esp_err_t e = stage_live_back_ensure(layer);
    if (e != ESP_OK) m3ApiReturn(e);
    stage_live_ahead_drop(layer);                 /* §7.7: built from the picture this replaces */
    lw_job_t j = { .op = LW_BEGIN, .layer = (uint8_t)layer, .src = (int8_t)(src < 0 ? -1 : src), .argb = argb };
    m3ApiReturn(orb_live_work_post(&j));
}

/* i32 stage_live_present(i32 layer) — 1: the back is the layer now; 0: still being drawn,
 * compared, or paced, ask again next tick; < 0 an error. The first ask after the draws
 * queues the worker's comparison of back and front (LW_DIFF); the swap takes its rows, so
 * only what the new picture changed is composed, in one blip, and the next swap waits on
 * that blip's cost (stage_live_swap_due). Or'd into layer (§6.28): ORB_LIVE_NOW (0x100)
 * skips that wait, for a step the owner asked for (a scrub); ORB_LIVE_PREPARE (0x200)
 * makes the comparison and never swaps (a picture drawn ahead, shown only if asked). */
#define LIVE_NOW     0x100
#define LIVE_PREPARE 0x200
m3ApiRawFunction(imp_stage_live_present)
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, arg);
    STAGE_GATE(ESP_ERR_INVALID_STATE);
    const int32_t layer = arg & 0xFF;
    if ((arg & ~(0xFF | LIVE_NOW | LIVE_PREPARE)) || layer >= STAGE_LIVE_N) m3ApiReturn(ESP_ERR_INVALID_ARG);
    if (orb_live_work_pending(layer)) m3ApiReturn(0);
    if (!orb_live_work_diff_ready(layer)) {
        lw_job_t j = { .op = LW_DIFF, .layer = (uint8_t)layer };
        const esp_err_t e = orb_live_work_post(&j);
        m3ApiReturn(e == ESP_OK ? 0 : e);
    }
    /* §7.7: the swap's planes are built ahead on the live worker, the other core, and a paced
     * swap waits for them (~70-100 ms) rather than compose its rows in the frame; a scrub's
     * step (NOW) takes them if they are ready and goes at once if not */
    const int16_t *ax0, *ax1;
    const bool ahead = orb_live_work_diff_peek(layer, &ax0, &ax1) && stage_live_ahead(layer, ax0, ax1);
    if (arg & LIVE_PREPARE) m3ApiReturn(0);       /* compared and held (§6.28) */
    if (!(arg & LIVE_NOW) && ahead && !stage_live_ahead_ready(layer)) m3ApiReturn(0);
    if (!(arg & LIVE_NOW) && !stage_live_swap_due()) m3ApiReturn(0);  /* paced by the last blip (§6.27) */
    const int16_t *x0 = NULL, *x1 = NULL;
    (void)orb_live_work_diff(layer, &x0, &x1);
    const esp_err_t e = stage_live_present(layer, x0, x1);
    m3ApiReturn(e == ESP_OK ? 1 : e);
}

m3ApiRawFunction(imp_stage_live_copy)
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, dst);
    m3ApiGetArg(int32_t, src);
    STAGE_GATE(ESP_ERR_INVALID_STATE);
    m3ApiReturn(stage_live_copy(dst, src));
}

/* radar-plan §2.11: u32 stage_values(void *buf, u32 cap, u32 *ver) — the theme's values,
 * their layout the app's own. Answers the full length (0 = none or no theme bound). */
m3ApiRawFunction(imp_stage_values)
{
    m3ApiReturnType(uint32_t);
    CALLER();
    m3ApiGetArgMem(uint8_t *, buf);
    m3ApiGetArg(uint32_t, cap);
    m3ApiGetArgMem(uint8_t *, pver);
    m3ApiCheckMem(buf, cap);
    m3ApiCheckMem(pver, 4);
    m3ApiWriteMem32(pver, 0);
    STAGE_GATE(0);
    uint16_t ver = 0;
    const uint32_t n = stage_values(buf, cap, &ver);
    m3ApiWriteMem32(pver, ver);
    m3ApiReturn(n);
}

m3ApiRawFunction(imp_stage_open)              /* i32 stage_open(orb_stage_info_t *out) — 20 B */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArgMem(uint8_t *, out);
    m3ApiCheckMem(out, 20);
    bool base = true;
    if (!STAGE_ON(s)) {              /* no theme of this app's is bound: it draws its own */
        memset(out, 0, 20);
        out[6] = CLK_PAT_NONE; out[7] = 1; out[8] = 0xFF;
        m3ApiReturn(ESP_OK);
    }
    if (stage_open(s->app, &base) != ESP_OK) m3ApiReturn(ESP_FAIL);
    uint16_t nr, nc, tn;
    uint8_t car, tr, sw, bg, pat = CLK_PAT_NONE;
    stage_info(&nr, &nc, &car, &tr, &sw, &bg, &tn);
    uint32_t ns = 0;
    {   /* theme-cache-plan §2.6: the app's sounds are its voice bank's */
        const orb_voice_t *vb = orb_theme_voice(s->app->slug, NULL);
        if (vb) { ns = vb->n; pat = vb->pattern; }
    }
    memset(out, 0, 20);
    memcpy(out + 0, &nr, 2);
    memcpy(out + 2, &nc, 2);
    const uint16_t ns16 = (uint16_t)ns;
    memcpy(out + 4, &ns16, 2);
    out[6] = pat; out[7] = base; out[8] = car; out[9] = tr; out[10] = sw; out[11] = bg;
    memcpy(out + 12, &tn, 2);
    m3ApiReturn(ESP_OK);
}

/* A theme record, copied verbatim: the guest's apps/sdk/clk_types.h is a byte copy
 * of the OS's (apps/sdk/orbsdk.py refuses a drift), and both sides are ILP32 LE. */
#define STAGE_COPY(fn, type, getter)                                                \
    m3ApiRawFunction(fn) {                                                         \
        m3ApiReturnType(int32_t);                                                  \
        CALLER();                                                                  \
        m3ApiGetArg(int32_t, i);                                                   \
        m3ApiGetArgMem(uint8_t *, out);                                            \
        m3ApiCheckMem(out, sizeof(type));                                          \
        STAGE_GATE(ESP_ERR_NOT_ALLOWED);                                            \
        const type *r = getter;                                                    \
        if (!r) m3ApiReturn(ESP_ERR_NOT_FOUND);                                    \
        memcpy(out, r, sizeof(type));                                              \
        m3ApiReturn(ESP_OK);                                                       \
    }
STAGE_COPY(imp_stage_row,  clk_row_t,  stage_row(i))
STAGE_COPY(imp_stage_comp, clk_comp_t, stage_comp(i))

/* theme-cache-plan §2.6: an app's sounds are its voice bank's, on the glass or off it. */
#define VOICE_ON(s) ((s) && (s)->app && orb_theme_voice((s)->app->slug, NULL))
m3ApiRawFunction(imp_stage_sound)               /* i32 stage_sound(i32 i, clk_sound_t *out) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, i);
    m3ApiGetArgMem(uint8_t *, out);
    m3ApiCheckMem(out, sizeof(clk_sound_t));
    const orb_voice_t *vb = s && s->app ? orb_theme_voice(s->app->slug, NULL) : NULL;
    if (!vb) m3ApiReturn(ESP_ERR_NOT_ALLOWED);
    if (i < 0 || (uint32_t)i >= vb->n) m3ApiReturn(ESP_ERR_NOT_FOUND);
    memcpy(out, &vb->s[i], sizeof(clk_sound_t));
    m3ApiReturn(ESP_OK);
}

m3ApiRawFunction(imp_stage_now)               /* void stage_now(i64 *t, i32 *frac, i32 *wall) */
{
    CALLER();
    m3ApiGetArgMem(int64_t *, pt);
    m3ApiGetArgMem(int32_t *, pf);
    m3ApiGetArgMem(int32_t *, pw);
    m3ApiCheckMem(pt, 8);
    m3ApiCheckMem(pf, 4);
    m3ApiCheckMem(pw, 4);
    if (!STAGE_ON(s)) m3ApiSuccess();
    time_t t; double f, w;
    stage_now(&t, &f, &w);
    m3ApiWriteMem64(pt, (int64_t)t);
    m3ApiWriteMem32(pf, (int32_t)(f * 1e9));
    m3ApiWriteMem32(pw, (int32_t)(w * 1e9));
    m3ApiSuccess();
}

m3ApiRawFunction(imp_stage_pose)              /* void stage_pose(i, ang_10, ox, oy) */
{
    CALLER();
    m3ApiGetArg(int32_t, i);
    m3ApiGetArg(int32_t, a);
    m3ApiGetArg(int32_t, ox);
    m3ApiGetArg(int32_t, oy);
    if (STAGE_ON(s)) stage_pose(i, a, ox, oy);
    m3ApiSuccess();
}

m3ApiRawFunction(imp_stage_frame)             /* i32 stage_frame(i, f) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, i);
    m3ApiGetArg(int32_t, f);
    m3ApiReturn(STAGE_ON(s) ? stage_frame(i, f) : 0);
}

m3ApiRawFunction(imp_stage_opacity)           /* void stage_opacity(i, opa) */
{
    CALLER();
    m3ApiGetArg(int32_t, i);
    m3ApiGetArg(int32_t, opa);
    if (STAGE_ON(s)) stage_opacity(i, opa);
    m3ApiSuccess();
}

m3ApiRawFunction(imp_stage_text)              /* i32 stage_text(i, const char *s, tone) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, i);
    GET_STR(str);
    m3ApiGetArg(int32_t, tone);
    m3ApiReturn(STAGE_ON(s) ? stage_text(i, str, tone) : 0);
}

m3ApiRawFunction(imp_stage_comp_set)          /* void stage_comp_set(i, value, live) */
{
    CALLER();
    m3ApiGetArg(int32_t, i);
    m3ApiGetArg(int32_t, v);
    m3ApiGetArg(int32_t, live);
    if (STAGE_ON(s)) stage_comp_set(i, v, live != 0);
    m3ApiSuccess();
}

m3ApiRawFunction(imp_stage_snd_ready)
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiReturn(VOICE_ON(s) && orb_sound_ready() &&
                (orb_svc_grants(s->app) & (1u << CAP_SOUND)) ? 1 : 0);
}

m3ApiRawFunction(imp_stage_snd_cfg)           /* void stage_snd_cfg(orb_stage_sound_cfg_t *) — 8 B */
{
    CALLER();
    m3ApiGetArgMem(uint8_t *, out);
    m3ApiCheckMem(out, 8);
    orb_sound_cfg_t c;
    orb_sound_cfg_get(&c);
    out[0] = c.volume; out[1] = c.tick; out[2] = c.chimes; out[3] = c.strikes;
    out[4] = c.jumps; out[5] = (uint8_t)c.quiet_from; out[6] = (uint8_t)c.quiet_to;
    out[7] = (uint8_t)c.pattern;
    m3ApiSuccess();
}

m3ApiRawFunction(imp_stage_snd_quiet)         /* i32 stage_snd_quiet(i32 hour) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, hour);
    m3ApiReturn(orb_sound_quiet_at(hour) ? 1 : 0);
}

m3ApiRawFunction(imp_stage_snd_play)          /* i32 stage_snd_play(i, flags, i64 at, i64 anchor) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, i);
    m3ApiGetArg(uint32_t, flags);
    m3ApiGetArg(int64_t, at);
    m3ApiGetArg(int64_t, anchor);
    m3ApiReturn(VOICE_ON(s) ? stage_snd_play_v(s->app, i, flags, at, anchor, 100) : -1);
}

m3ApiRawFunction(imp_stage_snd_play_v)        /* i32 stage_snd_play_v(i, flags, i64 at, i64 anchor, vol) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, i);
    m3ApiGetArg(uint32_t, flags);
    m3ApiGetArg(int64_t, at);
    m3ApiGetArg(int64_t, anchor);
    m3ApiGetArg(int32_t, vol);
    m3ApiReturn(VOICE_ON(s) ? stage_snd_play_v(s->app, i, flags, at, anchor, vol) : -1);
}

/* §61: the app's own picture for the carousel, for an app with no theme to show: its disc,
 * deflated (orbsdk compiles app.json's "icon" in, and orb_init hands it over with ORB_ICON).
 * Copied out of the module's memory, so the app may forget it. 0, or -1 for bytes that are
 * not a disc the OS can draw. */
#define ICON_MAX_BYTES (96u * 1024u)
m3ApiRawFunction(imp_icon)                    /* i32 icon(const void *z, u32 n, u32 side) */
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArgMem(const uint8_t *, z);
    m3ApiGetArg(uint32_t, n);
    m3ApiGetArg(uint32_t, side);
    if (n < 6 || n > ICON_MAX_BYTES || side < 64 || side > 466) m3ApiReturn(-1);     /* the glass */
    m3ApiCheckMem(z, n);
    if (!orb_inflate_head_ok(z, n)) m3ApiReturn(-1);
    uint8_t *copy = heap_caps_malloc(n, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!copy) m3ApiReturn(-1);
    memcpy(copy, z, n);
    if (s->icon) heap_caps_free(s->icon);
    s->icon = copy;
    s->icon_n = n;
    s->icon_side = (uint16_t)side;
    m3ApiReturn(0);
}

bool orb_wasm_icon(const orb_app_t *app, const uint8_t **z, uint32_t *n, uint16_t *side)
{
    const wasm_slot_t *s = slot_of_app(app);
    if (!s || !s->icon) return false;
    *z = s->icon; *n = s->icon_n; *side = s->icon_side;
    return true;
}

m3ApiRawFunction(imp_stage_snd_stop)
{
    CALLER();
    m3ApiGetArg(int32_t, h);
    if (s && s->app && h > 0) orb_sound_app_stop(s->app, h);    /* its own voices, on the glass or off */
    m3ApiSuccess();
}

m3ApiRawFunction(imp_stage_snd_active)
{
    m3ApiReturnType(int32_t);
    CALLER();
    m3ApiGetArg(int32_t, h);
    m3ApiReturn(s && s->app && h > 0 && orb_sound_app_active(s->app, h) ? 1 : 0);
}

m3ApiRawFunction(imp_stage_snd_reanchor)
{
    CALLER();
    m3ApiGetArg(int32_t, h);
    m3ApiGetArg(int64_t, anchor);
    if (s && s->app && h > 0 && orb_sound_app_active(s->app, h)) orb_sound_reanchor(h, anchor);
    m3ApiSuccess();
}

/* maths: the OS's libm, free */

#define MATH1(fn, call)                                                  \
    m3ApiRawFunction(fn) {                                               \
        m3ApiReturnType(double);                                         \
        CALLER();                                                        \
        m3ApiGetArg(double, x);                                          \
        m3ApiReturn(call);                                               \
    }
MATH1(imp_sin, sin(x))
MATH1(imp_cos, cos(x))
MATH1(imp_asin, asin(x))
MATH1(imp_acos, acos(x))

m3ApiRawFunction(imp_atan2)
{
    m3ApiReturnType(double);
    CALLER();
    m3ApiGetArg(double, y);
    m3ApiGetArg(double, x);
    m3ApiReturn(atan2(y, x));
}

m3ApiRawFunction(imp_fmod)
{
    m3ApiReturnType(double);
    CALLER();
    m3ApiGetArg(double, x);
    m3ApiGetArg(double, y);
    m3ApiReturn(fmod(x, y));
}

/* Name, signature, host fn. The signature is wasm3's raw-call notation: the result
 * first, then the params in parens — "i(ii)" is two i32 args and an i32 back; 'I' is
 * i64, 'F' f64, 'v' nothing. m3_bind.c's SignatureToFuncType has no case for '_', so
 * the module-dump spelling ("ii_i") parses its params as returns and throws "malformed
 * signature; return count overflow" — caught on the bench enabling the first
 * import-bearing module 2026-10-21. apps/sdk/orb.h is the other half of this table:
 * a row here and a declaration there move together. */
typedef struct {
    const char *module;
    const char *name;
    const char *sig;
    M3RawCall   fn;
} wasm_bind_t;

static const wasm_bind_t s_binds[] = {
    { "orb", "now",           "i(ii)",     imp_now },
    { "orb", "frame_ms",      "i(i)",      imp_frame_ms },
    { "orb", "uptime_ms",     "i()",       imp_uptime_ms },
    { "orb", "uptime_us",     "I()",       imp_uptime_us },
    { "orb", "localtime",     "i(Ii)",     imp_localtime },
    { "orb", "tz_offset",     "i(I)",      imp_tz_offset },
    { "orb", "log",           "v(i)",      imp_log },
    { "orb", "cfg_get",       "i(ii)",     imp_cfg_get },
    { "orb", "cfg_set",       "i(ii)",     imp_cfg_set },
    { "orb", "cfg_get_str",   "i(iii)",    imp_cfg_get_str },
    { "orb", "cfg_set_str",   "i(ii)",     imp_cfg_set_str },
    { "orb", "cfg_gen",       "i()",       imp_cfg_gen },
    { "orb", "set_beat",      "i(i)",      imp_set_beat },
    { "orb", "burst",         "v(i)",      imp_burst },
    { "orb", "ui_create",     "i(ii)",     imp_ui_create },
    { "orb", "ui_set",        "v(iii)",    imp_ui_set },
    { "orb", "ui_text",       "v(ii)",     imp_ui_text },
    { "orb", "ui_align",      "v(iiii)",   imp_ui_align },
    { "orb", "ui_refresh",    "v()",       imp_ui_refresh },
    { "orb", "cv_create",     "i(iii)",    imp_cv_create },
    { "orb", "cv_fill",       "v(ii)",     imp_cv_fill },
    { "orb", "cv_pixel",      "v(iiii)",   imp_cv_pixel },
    { "orb", "cv_ring",       "v(iiiii)",  imp_cv_ring },
    { "orb", "cv_disc",       "v(iiiii)",  imp_cv_disc },
    { "orb", "cv_line",       "v(iiiiii)", imp_cv_line },
    { "orb", "cv_text",       "v(iiiiiii)", imp_cv_text },
    { "orb", "cv_flush",      "v(i)",      imp_cv_flush },
    { "orb", "armed",         "v(i)",      imp_armed },
    { "orb", "knob_dial",     "v()",       imp_knob_dial },
    { "orb", "sound_play",    "i(iii)",    imp_sound_play },
    { "orb", "ring_set",      "i(i)",      imp_ring_set },
    { "orb", "ring_clear",    "i()",       imp_ring_clear },
    { "orb", "press_claim",   "i(i)",      imp_press_claim },   /* §64.13: claim/release the lent press */
    { "orb", "press_lent",    "i()",       imp_press_lent },    /* §64.13: how many presses the OS queued */
    { "orb", "sound_stop",    "v(i)",      imp_sound_stop },
    { "orb", "sound_active",  "i(i)",      imp_sound_active },
    { "orb", "home",          "i(i)",      imp_home },
    { "orb", "home_gen",      "i()",       imp_home_gen },
    { "orb", "place",         "i(ii)",     imp_place },
    { "orb", "place_zone",    "i(iIi)",    imp_place_zone },
    { "orb", "places_gen",    "i()",       imp_places_gen },
    { "orb", "net_keep",      "i(i)",      imp_net_keep },
    { "orb", "blob_len",      "i(i)",      imp_blob_len },
    { "orb", "blob_park",     "i(i)",      imp_blob_park },
    { "orb", "blob_load",     "i(i)",      imp_blob_load },
    { "orb", "blob_state",    "i(i)",      imp_blob_state },
    { "orb", "blob_free",     "v(i)",      imp_blob_free },
    { "orb", "cv_png8",       "i(ii)",     imp_cv_png8 },
    { "orb", "map_open",      "i(ii)",     imp_map_open },
    { "orb", "map_ready",     "i(i)",      imp_map_ready },
    { "orb", "map_draw",      "i(iiiii)",  imp_map_draw },
    { "orb", "map_mark",      "i(iii)",    imp_map_mark },
    { "orb", "map_project",   "i(iiiii)",  imp_map_project },
    { "orb", "map_close",     "v(i)",      imp_map_close },
    { "orb", "maps_gen",      "i()",       imp_maps_gen },
    { "orb", "photo_count",   "i()",       imp_photo_count },   /* gal2-4: the gallery, cap photos */
    { "orb", "photo_gen",     "i()",       imp_photo_gen },
    { "orb", "photo_show",    "i(i)",      imp_photo_show },
    { "orb", "photo_glance",  "i(i)",      imp_photo_glance },  /* gal6 §3: the quick look */
    { "orb", "photo_swap",    "i(iii)",    imp_photo_swap },   /* gal7 ruling 24: the app names the transition */
    { "orb", "photo_ready",   "i()",       imp_photo_ready },
    { "orb", "photo_nudge",   "i(ii)",     imp_photo_nudge },   /* design §13.2: the burn-in drift */
    { "orb", "album_count",   "i()",       imp_album_count },   /* gal7-2 ruling 25: the albums,  */
    { "orb", "album_name",    "i(iii)",    imp_album_name },    /* cap photos, one shared         */
    { "orb", "album_photos",  "i(i)",      imp_album_photos },  /* selection the whole card       */
    { "orb", "album_select",  "i(i)",      imp_album_select },  /* sees through to the album wall */
    { "orb", "units",         "i(i)",      imp_units },
    { "orb", "units_gen",     "i()",       imp_units_gen },
    { "orb", "units_pressure", "i()",      imp_units_pressure },
    { "orb", "power_request", "i(ii)",     imp_power_request },
    { "orb", "wake",          "i(i)",      imp_wake },
    { "orb", "net_request",   "i(iiiiii)", imp_net_request },
    { "orb", "net_header",    "i(iii)",    imp_net_header },
    { "orb", "json_begin",    "i(ii)",     imp_json_begin },
    { "orb", "json_next",     "i(i)",      imp_json_next },
    { "orb", "json_skip",     "i()",       imp_json_skip },
    { "orb", "net_info",      "i(i)",      imp_net_info },
    { "orb", "net_read",      "i(iii)",    imp_net_read },
    { "orb", "net_free",      "v()",       imp_net_free },
    { "orb", "net_cred",      "i(i)",      imp_net_cred },
    { "orb", "stage_open",     "i(i)",      imp_stage_open },
    { "orb", "stage_values",   "i(iii)",    imp_stage_values },
    { "orb", "stage_live",     "i(iii)",    imp_stage_live },
    { "orb", "stage_live_merge", "i(i)",    imp_stage_live_merge },
    { "orb", "stage_live_format", "i(ii)",  imp_stage_live_format },
    { "orb", "stage_live_copy",  "i(ii)",   imp_stage_live_copy },
    { "orb", "stage_live_back",  "i(iii)",  imp_stage_live_back },
    { "orb", "stage_live_present", "i(i)",  imp_stage_live_present },
    { "orb", "stage_row",      "i(ii)",     imp_stage_row },
    { "orb", "stage_comp",     "i(ii)",     imp_stage_comp },
    { "orb", "stage_sound",    "i(ii)",     imp_stage_sound },
    { "orb", "stage_now",      "v(iii)",    imp_stage_now },
    { "orb", "stage_pose",     "v(iiii)",   imp_stage_pose },
    { "orb", "stage_frame",    "i(ii)",     imp_stage_frame },
    { "orb", "stage_opacity",  "v(ii)",     imp_stage_opacity },
    { "orb", "stage_text",     "i(iii)",    imp_stage_text },
    { "orb", "stage_comp_set", "v(iii)",    imp_stage_comp_set },
    { "orb", "stage_snd_ready",    "i()",      imp_stage_snd_ready },
    { "orb", "stage_snd_cfg",      "v(i)",     imp_stage_snd_cfg },
    { "orb", "stage_snd_quiet",    "i(i)",     imp_stage_snd_quiet },
    { "orb", "stage_snd_play",     "i(iiII)",  imp_stage_snd_play },
    { "orb", "stage_snd_play_v",   "i(iiIIi)", imp_stage_snd_play_v },
    { "orb", "stage_snd_stop",     "v(i)",     imp_stage_snd_stop },
    { "orb", "icon",               "i(iii)",   imp_icon },
    { "orb", "stage_snd_active",   "i(i)",     imp_stage_snd_active },
    { "orb", "stage_snd_reanchor", "v(iI)",    imp_stage_snd_reanchor },
    { "orb", "sin",           "F(F)",      imp_sin },
    { "orb", "cos",           "F(F)",      imp_cos },
    { "orb", "asin",          "F(F)",      imp_asin },
    { "orb", "acos",          "F(F)",      imp_acos },
    { "orb", "atan2",         "F(FF)",     imp_atan2 },
    { "orb", "fmod",          "F(FF)",     imp_fmod },
};

/* Apply every import the module actually declared. m3_LinkRawFunction on a name the
 * module does not import returns m3Err_functionLookupFailed — expected, not a failure:
 * an app that never asked for "orb.now" must not fail to load over it. Only a real
 * link error (moduleNotLinked, an import-type mismatch, say) is worth surfacing.
 * Extra services (orb_app_net.c) append their own rows through orb_wasm_bind_more. */
/* The last load's refusal, as the owner should read it: the install ladder copies it onto
 * the row (orb_svc_note_refused), so the menu and the hub say why, not only the log. */
static char s_load_why[96];
const char *orb_wasm_load_why(void) { return s_load_why; }

static M3Result bind_imports(IM3Module mod)
{
    for (size_t i = 0; i < sizeof s_binds / sizeof s_binds[0]; i++) {
        M3Result r = m3_LinkRawFunction(mod, s_binds[i].module, s_binds[i].name,
                                        s_binds[i].sig, s_binds[i].fn);
        if (r && r != m3Err_functionLookupFailed) return r;
    }
    /* Every import the module declares must now be linked. One this OS does not bind
     * — a module built for an older or newer surface — would otherwise run until it
     * called it, and wasm3 calling an unlinked import traps or jumps through nothing
     * (orb-A 2026-11-01: an InstructionFetchError at a PSRAM address, then two C2
     * strikes, from a flights module still importing the retired net_get). Refuse it
     * at load, by name, before any of its code runs. */
    const char *missing = m3_FirstUnlinkedImport(mod);
    if (missing) {
        ESP_LOGE(TAG, "module imports orb.%s, which this OS does not provide — rebuild the app",
                 missing);
        snprintf(s_load_why, sizeof s_load_why,
                 "needs orb.%s, which this firmware lacks: update the firmware", missing);
        return "the app imports a function this OS does not provide";
    }
    return m3Err_none;
}

/* ---- OS -> guest: run one export if the module has it -------------------- */

static wasm_slot_t *slot_of_app(const orb_app_t *app)
{
    if (!app || app->flash_slot < 0 || app->flash_slot >= WASM_N_SLOTS)
        return NULL;
    return &s_slot[app->flash_slot];
}

/* Call one resolved export. A missing export is a no-op true (the compiled tier's
 * "NULL hook is skipped" rule). A trap bills C2 and reports false — D27: "a trapping
 * module bills a C2 fault, so two strikes mark the app failed and the dial boots to
 * the clock." The row's own app is the caller, so the broker's fault record fills
 * exactly as a compiled app's would; the reason fits the broker's 48-byte field.
 * Once the second strike lands (orb_svc_faulted true) the engine state is released
 * here, so a module that would trap on every beat cannot bill an NVS write per beat:
 * the strikes stay the two the owner consented to, and the next boot's init_all
 * refuses the row (C2's boot-into-clock rule, which needs no wasm-specific path). */
/* Wall time inside the guest, by entry: the frame report's split of the display
 * task's second between the app's frame (orb_tick) and its service pass. */
static uint64_t s_entry_us[3];                 /* tick, service, every other entry */
/* The same time by slot and entry, with call counts: which guest owns the rest. */
static uint32_t s_se_us[WASM_N_SLOTS][W_COUNT], s_se_n[WASM_N_SLOTS][W_COUNT];
static uint32_t s_se_max[WASM_N_SLOTS][W_COUNT], s_se_small[WASM_N_SLOTS][W_COUNT];   /* slowest call; calls under 300 us */

/* The heaviest (slot, entry) since the last call, into `out`; the table restarts. */
void orb_wasm_bench_top(char *out, size_t cap)
{
    int bs = -1, be = -1;
    uint32_t bu = 0;
    size_t used = 0;
    out[0] = 0;
    for (int k = 0; k < 3; k++) {
        bs = be = -1; bu = 0;
        for (int i = 0; i < WASM_N_SLOTS; i++)
            for (int e = 0; e < W_COUNT; e++)
                if (s_se_us[i][e] > bu) { bu = s_se_us[i][e]; bs = i; be = e; }
        if (bs < 0) break;
        const wasm_slot_t *s = &s_slot[bs];
        used += (size_t)snprintf(out + used, used < cap ? cap - used : 0, "%s%s.%s %ums/%u (max %uus, %u<300us)",
                                 k ? ", " : "", s->app && s->app->slug ? s->app->slug : "?",
                                 s_entries[be].export_name + 4, (unsigned)(bu / 1000),
                                 (unsigned)s_se_n[bs][be], (unsigned)s_se_max[bs][be],
                                 (unsigned)s_se_small[bs][be]);
        s_se_us[bs][be] = 0;      /* taken: the next pass finds the runner-up */
    }
    memset(s_se_us, 0, sizeof s_se_us);
    memset(s_se_n, 0, sizeof s_se_n);
    used += (size_t)snprintf(out + used, used < cap ? cap - used : 0,
                             " | sync %ums guest_call %ums m3_Call %ums",
                             (unsigned)(s_ovh_sync_us / 1000), (unsigned)(s_ovh_gc_us / 1000),
                             (unsigned)(s_ovh_m3_us / 1000));
    s_ovh_sync_us = s_ovh_gc_us = s_ovh_m3_us = 0;
    memset(s_se_max, 0, sizeof s_se_max);
    memset(s_se_small, 0, sizeof s_se_small);
}

/* The longest single guest call outside the dial's own tick since the last read: a parked
 * app's service pass runs on the display core between frames (orb_app_service_all), so one
 * long pass is a late frame however small the average (plan §49.15). */
static volatile uint32_t s_bg_max_us;
uint32_t orb_wasm_bench_bg_max_us(bool reset)
{
    const uint32_t v = s_bg_max_us;
    if (reset) s_bg_max_us = 0;
    return v;
}

void orb_wasm_bench_us(uint64_t *tick, uint64_t *service, uint64_t *other)
{
    if (tick) *tick = s_entry_us[0];
    if (service) *service = s_entry_us[1];
    if (other) *other = s_entry_us[2];
}

static bool wasm_call(wasm_slot_t *s, int entry, const void *argv[], uint32_t argc)
{
    IM3Function f = s->fn[entry];
    if (!f) return true;
    const int64_t ts = esp_timer_get_time();
    mirror_sync(s);                            /* flash reads happen here, not on the guest stack */
    const int64_t t0 = esp_timer_get_time();
    s_ovh_sync_us += (uint64_t)(t0 - ts);
    M3Result r = guest_call(f, argc, argv);
    s_ovh_gc_us += (uint64_t)(esp_timer_get_time() - t0);
    const uint32_t dt = (uint32_t)(esp_timer_get_time() - t0);
    s_entry_us[entry == W_TICK ? 0 : entry == W_SERVICE ? 1 : 2] += dt;
    if (entry != W_TICK && dt > s_bg_max_us) s_bg_max_us = dt;
    {
        const int si = (int)(s - s_slot);
        if (si >= 0 && si < WASM_N_SLOTS) {
            s_se_us[si][entry] += dt; s_se_n[si][entry]++;
            if (dt > s_se_max[si][entry]) s_se_max[si][entry] = dt;
            if (dt < 300) s_se_small[si][entry]++;
        }
    }
    if (r) {
        M3ErrorInfo info;
        m3_GetErrorInfo(s->rt, &info);
        char why[48];
        snprintf(why, sizeof why, "wasm trapped in %s", s_entries[entry].export_name);
        ESP_LOGE(TAG, "\"%s\" %s: %s%s%s", s->app ? s->app->slug : "?", why, r,
                 info.message ? " (" : "", info.message ? info.message : "");
        /* the fault's record (48 B, kept in NVS for the app's page) names the trap, not only
         * where: "orb_input: [trap] out of bounds memory access" says what a post-mortem needs */
        snprintf(why, sizeof why, "%s: %s", s_entries[entry].export_name, r);
        m3_ResetErrorInfo(s->rt);
        orb_svc_note_fault(s->app, why);
        orb_press_drop(slot_index(s));   /* §64.13: a trapped claimant loses its lent presses now */
        if (s->app && orb_svc_faulted(s->app)) {
            ESP_LOGE(TAG, "\"%s\" failed twice — engine state released until reinstall",
                     s->app->slug);
            orb_wasm_unload((int)(s - s_slot));   /* s points into s_slot; the index is its own */
        }
        return false;
    }
    return true;
}

/* ---- the iface every wasm app shares -------------------------------------
 *
 * Each hook finds the row's instance and runs the matching export. The page is the
 * app's own (orb_ui.c), built by its orb_init through the ui_* imports and handed to
 * the registry by screen(). The beat is the shim's timer, armed between activate or
 * resume and suspend. */

/* An export's i32 result, or `dflt` when it is absent or trapped. */
static int32_t wasm_call_i32(wasm_slot_t *s, int entry, const void *argv[], uint32_t argc,
                             int32_t dflt)
{
    if (!s->fn[entry] || !wasm_call(s, entry, argv, argc) || !s->rt) return dflt;
    int32_t v = dflt;
    if (m3_GetResultsV(s->fn[entry], &v)) return dflt;
    return v;
}

static esp_err_t wasm_init(orb_app_t *app)
{
    wasm_slot_t *s = slot_of_app(app);
    if (!s || !s->rt) return ESP_FAIL;          /* never loaded: nothing to build */
    if (!orb_ui_screen(slot_index(s))) return ESP_ERR_NO_MEM;
    /* The app the live theme belongs to gets the stage (D50), built here on
     * the task's own stack (it touches the bank, the scheduler and the layer table)
     * before its orb_init can ask what it holds. */
    s->stage = app->slug && orb_theme_has(app->slug);   /* theme-pool-plan P4: its own */
    bool base = true;
    if (s->stage) {
        if (stage_open(app, &base) != ESP_OK) s->stage = false;
    }
    /* What its orb_init believed, recorded for the one thing that cannot be re-derived from
     * the theme alone: an app that built its plain face under a theme it had not seen yet
     * (a store chose after the boot load) must be restarted when that theme lands, and an
     * app that built themed labels must be restarted when the theme is let go. */
    s->init_themed = s->stage && !base;
    s_budget_ms = ORB_WASM_INIT_BUDGET_MS;
    const int32_t r = wasm_call_i32(s, W_INIT, NULL, 0, ESP_FAIL);
    s_budget_ms = ORB_WASM_CALL_BUDGET_MS;
    if (r != 0) ESP_LOGW(TAG, "\"%s\" refused to start (%ld)", app->slug, (long)r);
    ESP_LOGI(TAG, "\"%s\" started; guest stack peak %u of %u B", app->slug,
             (unsigned)orb_wasm_stack_peak(), (unsigned)ORB_WASM_NATIVE_STACK);
    return r == 0 ? ESP_OK : ESP_FAIL;
}

/* An app decides at init whether it has a stage (wasm_init), and on a fresh install it is
 * loaded at the boot the install asks for, before the hub's seed has chosen its theme: it
 * came up stageless, the store chose for it off the glass, and every arrival after found no
 * stage and posted no fill. Flights on a clean Gold never wore its theme (owner, 2026-11-09).
 * An arrival looks again, as a store for the app on the glass does (orb_wasm_theme_changed). */
static void stage_recheck(wasm_slot_t *s, orb_app_t *app)
{
    if (!s->stage && app->slug && orb_theme_has(app->slug)) s->stage = true;
}

static esp_err_t wasm_activate(orb_app_t *app)
{
    wasm_slot_t *s = slot_of_app(app);
    if (!s || !s->rt) return ESP_FAIL;
    s->on_glass = true;
    stage_recheck(s, app);
    if (!wasm_call(s, W_ACTIVATE, NULL, 0)) return ESP_FAIL;
    if (s->rt) beat_apply(s);
    if (s->stage && stage_bind(app) == ESP_OK)   /* its own theme on its own page */
        stage_run(true);                          /* the stage's frames, which call orb_tick */
    /* theme-cache-plan §2.4: its theme left; ruling 2: the fill's face holds the glass while
     * it comes back (one already running for it, from a visit before, included) */
    if (s->stage) { (void)orb_theme_fill_post(app->slug); orb_strip_fill_face(app); }
    return ESP_OK;
}

static struct _lv_obj_t *wasm_screen(orb_app_t *app)
{
    wasm_slot_t *s = slot_of_app(app);
    return s ? orb_ui_screen(slot_index(s)) : NULL;
}

static void wasm_suspend(orb_app_t *app)
{
    wasm_slot_t *s = slot_of_app(app);
    if (!s) return;
    s->on_glass = false;
    beat_apply(s);
    orb_theme_fill_pause(app->slug);             /* theme-cache-plan ruling 5 */
    if (s->stage && stage_bound(app)) stage_run(false);
    if (s->rt) (void)wasm_call(s, W_SUSPEND, NULL, 0);
}

static void wasm_resume(orb_app_t *app)
{
    wasm_slot_t *s = slot_of_app(app);
    if (!s || !s->rt) return;
    s->on_glass = true;
    stage_recheck(s, app);
    (void)wasm_call(s, W_RESUME, NULL, 0);
    if (s->rt) beat_apply(s);
    if (s->stage && stage_bind(app) == ESP_OK) stage_run(true);
    if (s->stage) { (void)orb_theme_fill_post(app->slug); orb_strip_fill_face(app); }   /* §2.4 */
}

/* theme-cache-plan §2.4, §63: the app's theme landed while it was on the glass. An app decides
 * at orb_init what its theme gives it (D50), and a resume cannot unmake the face it built
 * without one, so every landing restarts the app in place whatever its init saw: the restart
 * re-runs orb_init over the same bytes already in PSRAM, and the app answers with the layout
 * its new theme calls for. (The old rebind-and-resume branch was the wrong answer twice over:
 * Gold, 2026-11-09, a fresh flights install wore its theme over its own clock face, and an app
 * that came up themed kept a stale face when its theme changed.) LVGL task. */
void orb_wasm_theme_landed(orb_app_t *app)
{
    wasm_slot_t *s = slot_of_app(app);
    if (!s || !s->rt || !s->on_glass) return;
    orb_strip_drop_full();                        /* the face's big plane: the restart needs the room */
    (void)wasm_restart(app, "its theme landed");
}

void orb_wasm_theme_release(orb_app_t *app)
{
    wasm_slot_t *s = slot_of_app(app);
    if (!s || !s->stage || !stage_bound(app)) return;
    if (stage_rebind(app) == ESP_OK && s->on_glass) stage_run(true);
    /* The app reads its stage at an arrival (the clock hides its labels under a theme):
     * on the glass it is told to read it again, or a theme removed with no fill to follow
     * left the clock bare with its labels hidden and nothing drawn (Gold, 2026-11-09). */
    if (s->rt && s->on_glass) (void)wasm_call(s, W_RESUME, NULL, 0);
}

void orb_wasm_theme_changed(orb_app_t *app)
{
    wasm_slot_t *s = slot_of_app(app);
    if (!s || !s->rt || !s->on_glass) return;
    s->stage = true;
    if (orb_theme_fill_post(app->slug)) orb_strip_fill_face(app);
}

/* ---- the in-place restart ---------------------------------------------------
 *
 * An app decides what it draws in orb_init (theme-cache-plan §2.4, D50): themed apps build
 * the theme's labels, unthemed ones their own canvas and widgets. That decision used to be
 * good until the reboot, and since a theme can now land (a fill) and go (a removal) with no
 * reboot, an app can be left holding the wrong answer. Releasing the engine and loading the
 * SAME code again is the one thing that runs its orb_init over — no reboot, no reinstall,
 * and no flash read, because the engine already owns a PSRAM copy of the image.
 *
 * It is also the base a no-reboot install will use: that one swaps the code, this one only
 * re-reads it, and both need the same release/load/init/activate ladder. */

/* The page a restart puts up while its own comes down. orb_ui_release keeps a page that is
 * LVGL's active screen standing (a trapping app must not leave the display with nothing to
 * draw), so an on-glass app's widgets could never be freed under it: the dial looks at
 * something else first. Made once, reused, never freed: one black screen with no children. */
static lv_obj_t *s_restart_scr;

static lv_obj_t *restart_placeholder(void)
{
    if (s_restart_scr) return s_restart_scr;
    lv_obj_t *ph = lv_obj_create(NULL);
    if (!ph) return NULL;
    lv_obj_set_style_bg_color(ph, lv_color_black(), 0);
    lv_obj_set_style_bg_opa(ph, LV_OPA_COVER, 0);
    lv_obj_set_style_pad_all(ph, 0, 0);
    lv_obj_set_scrollable(ph, false);
    lv_obj_set_scrollbar_mode(ph, LV_SCROLLBAR_MODE_OFF);
    s_restart_scr = ph;
    return ph;
}

/* `why` is the caller's reason, for the log: "asked", "its theme landed", "its theme was
 * removed". Every trigger is posted with lv_async_call, so this runs on the LVGL task and
 * never on the guest's own stack or inside a guest call — releasing the runtime the caller
 * would have come back into is exactly the fault that rule keeps off the dial. */
static esp_err_t wasm_restart(orb_app_t *app, const char *why)
{
    wasm_slot_t *s = slot_of_app(app);
    if (!s || !s->rt) return ESP_ERR_INVALID_STATE;
    if (!app->slug) return ESP_ERR_INVALID_STATE;

    const int  slot = slot_index(s);
    const bool on   = s->on_glass;

    /* The stage's layers are children of the app's page, and a stage still bound to this app
     * would answer "already bound" to the new init and keep pointers into the page released
     * below: let it go while the page still stands. */
    stage_unbind(app);
    orb_photos_unbind(slot);                      /* gal2-3: the page dies below; drop the viewer with it */
    if (on) {
        lv_obj_t *ph = restart_placeholder();
        if (!ph) ESP_LOGW(TAG, "\"%s\": restart: no placeholder page — its own stays until the dial moves",
                          app->slug);
        else lv_screen_load(ph);
    }

    /* The image comes out of the slot before the slot comes down: slot_release would free it
     * with everything else, and the restart is loading those exact bytes. */
    uint8_t     *bytes = s->code;
    const uint32_t len = s->code_len;
    orbapp_hdr_t   hdr = s->hdr;
    s->code = NULL;
    slot_release(s);

    if (!bytes || !len) {                          /* a slot with no image to reload: nothing to restart */
        ESP_LOGE(TAG, "\"%s\": restart (%s): the engine held no copy of its code", app->slug, why);
        orb_svc_note_refused(app, "the engine held no copy of its code to reload");
        return ESP_ERR_INVALID_STATE;
    }

    esp_err_t e = orb_wasm_load(slot, &hdr, bytes, len);   /* makes its own copy */
    heap_caps_free(bytes);
    if (e != ESP_OK) {
        /* Left unloaded, exactly as a boot load that refused leaves it: the row says why, the
         * dial says why, and the next boot's apply_code tries again from flash. */
        const char *w = orb_wasm_load_why()[0] ? orb_wasm_load_why() : "the engine refused its code on restart";
        orb_svc_note_refused(app, w);
        ESP_LOGE(TAG, "\"%s\" could not be restarted (%s): %s", app->slug, why, w);
        if (on) ESP_LOGE(TAG, "\"%s\" left the glass showing nothing until the dial moves", app->slug);
        return e;
    }

    orb_wasm_bind_app(slot, app);                  /* the broker sees its real caller again */
    if (wasm_init(app) != ESP_OK)                  /* its orb_init, again, with today's answer */
        ESP_LOGW(TAG, "\"%s\": restarted, and its init refused — as at a boot load", app->slug);

    if (on) {
        lv_obj_t *pg = orb_ui_screen(slot);        /* its init made it; NULL: no face to show */
        if (!pg) {
            ESP_LOGE(TAG, "\"%s\": restarted with no page — the placeholder stays", app->slug);
        } else {
            lv_screen_load(pg);
            if (wasm_activate(app) != ESP_OK)
                ESP_LOGW(TAG, "\"%s\": restarted on the glass, activate refused", app->slug);
        }
    }
    ESP_LOGI(TAG, "\"%s\" restarted in place (%s)", app->slug, why);
    return ESP_OK;
}

esp_err_t orb_wasm_restart(orb_app_t *app)
{
    return wasm_restart(app, "asked");
}

/* §63: the app that owned this slot was uninstalled while the dial was running, and
 * its registry row is already gone — so nothing can call into the engine again, but
 * the memory it holds is real and the owner's table says a delete frees it. The door
 * runs on the httpd task, where a release would land beside a guest call in flight;
 * it posts here instead, so this runs on the LVGL task like every other teardown.
 * Idempotent: a slot with nothing resident is a success, not a fault.
 *
 * The one thing that must not happen is freeing a page the glass is showing. A row
 * the dial still holds gets the restart path's placeholder first, and if even that
 * cannot be built the state stays: the reboot it waited for is a smaller failure than
 * a load of freed memory. */
void orb_wasm_evict(int slot)
{
    if (slot < 0 || slot >= WASM_N_SLOTS) return;
    wasm_slot_t *s = &s_slot[slot];
    if (!s->rt && !s->env && !s->code && !s->beat) return;      /* nothing to evict */
    orb_app_t *app = s->app;
    /* §63: this must never run under a page that stands. The uninstall door moved the
     * dial off the row before it posted this, and the beat timer parks off-glass, so
     * the guard is for the case that should not happen — and when it does, the honest
     * answer is to leave the memory alone and say so, not to tear the glass down. */
    if (s->on_glass || (app && (orb_app_current() == app || app->active))) {
        ESP_LOGW(TAG, "evict slot %d skipped: its page is still the glass — its engine "
                      "state waits for a later eviction or a reboot", slot);
        return;
    }
    if (app) stage_unbind(app);
    slot_release(s);
    ESP_LOGI(TAG, "evicted slot %d — its engine state is freed", slot);
}

/* A theme removal let this app's theme go (orb_theme.c's clear_job, posted to the LVGL task).
 * The app built its themed face and there is no theme to draw now: an orb_theme_release's
 * resume would leave it with labels pointed at a stage that is not there (the clock, Gold,
 * 2026-11-09). Only a themed init is restarted — an app that came up bare stays bare. */
void orb_wasm_theme_gone(orb_app_t *app)
{
    const wasm_slot_t *s = slot_of_app(app);
    if (!s || !s->rt || !s->init_themed) return;
    if (orb_theme_has(app->slug)) return;              /* its theme is still here or coming back */
    (void)wasm_restart(app, "its theme was removed");
}

static void wasm_show(orb_app_t *app)
{
    wasm_slot_t *s = slot_of_app(app);
    if (s && s->rt) (void)wasm_call(s, W_SHOW, NULL, 0);
}

static void wasm_input(orb_app_t *app, int32_t delta, bool pressed)
{
    wasm_slot_t *s = slot_of_app(app);
    /* The router hands an armed app every 10 ms poll, event or not. A guest is called
     * for a real detent or press only: a dial app is armed whenever it shows, and a kick
     * per empty poll ran its stage at 100 ticks a second (Gold, 2026-11-06). */
    if (!delta && !pressed) return;
    if (s && s->rt) {
        if (s->dial) delta = knob_accel(&s->accel, delta, esp_timer_get_time());
        uint32_t a[2] = { (uint32_t)delta, pressed ? 1u : 0u };
        const void *argv[2] = { &a[0], &a[1] };
        (void)wasm_call(s, W_INPUT, argv, 2);
        /* What the knob changed reaches the glass on the next frame, not the next beat. */
        if (s->stage && s->on_glass && stage_bound(app)) orb_sched_kick(300);
    }
}

/* A press-and-turn: only a guest that exports orb_push takes it (having the export is
 * the opt-in), so every other app keeps receiving the clicks as ordinary turns. */
static bool wasm_push(orb_app_t *app, int32_t delta)
{
    wasm_slot_t *s = slot_of_app(app);
    if (!s || !s->rt || !s->fn[W_PUSH]) return false;
    uint32_t a = (uint32_t)delta;
    const void *argv[1] = { &a };
    (void)wasm_call(s, W_PUSH, argv, 1);
    if (s->stage && s->on_glass && stage_bound(app)) orb_sched_kick(300);
    return true;
}

static bool wasm_armed(const orb_app_t *app)
{
    wasm_slot_t *s = slot_of_app(app);
    return s ? (s->armed || s->dial) : false;   /* a dial app owns the turn while it shows */
}

/* The guest answers the state it took: an app with no editor stays unarmed on a
 * press (the dial's repeater is exactly that), and the router reads it back here. */
static void wasm_set_armed(orb_app_t *app, bool armed)
{
    wasm_slot_t *s = slot_of_app(app);
    if (!s || !s->rt) return;
    if (!s->fn[W_SET_ARMED]) { s->armed = armed; return; }
    uint32_t a = armed ? 1u : 0u;
    const void *argv[1] = { &a };
    s->armed = wasm_call_i32(s, W_SET_ARMED, argv, 1, 0) != 0;
}

/* While something of the OS's wants PSRAM (the theme carousel, §61), an app off the glass
 * gives back its kept bodies and maps at once, not 15 minutes on (owner, 2026-11-08). */
#define ROOM_HOLD_US (2 * 1000000)
static int64_t s_room_us;
void orb_app_want_room(void) { s_room_us = esp_timer_get_time(); }

/* §6.21: the glass region runs short: every app off the glass gives back its lingering
 * kept bodies (to the card, §70) and maps now. LVGL task (orb_glass_set_reclaim's caller). */
static void glass_reclaim(void)
{
    for (int i = 0; i < WASM_N_SLOTS; i++) {
        if (!s_slot[i].rt || s_slot[i].on_glass) continue;
        /* §70: to the card, read back on the return (no fetch); freed only with no card */
        if (orb_blob_used(i) && !orb_blob_shed(i)) orb_blob_free_all(i);
        orb_map_drop(i);
    }
}

/* gal2-3: the photo viewer's glass seam. The firmware's answer is the page's
 * own on_glass flag — the same truth orb_photos_note_glass is driven from two
 * lines below; the host suite scripts this symbol instead. */
bool orb_photos_on_glass(int slot)
{
    if (slot < 0 || slot >= WASM_N_SLOTS) return false;
    return s_slot[slot].on_glass;
}

/* §71.3: the photo binds' scope step asks whose slot this is, by its registered slug. */
const char *orb_photos_slot_slug(int slot)
{
    if (slot < 0 || slot >= WASM_N_SLOTS || s_slot[slot].app == NULL) return NULL;
    return s_slot[slot].app->slug;
}

static void wasm_service(orb_app_t *app)
{
    static bool reclaim_set;
    if (!reclaim_set) { orb_glass_set_reclaim(glass_reclaim); reclaim_set = true; }
    wasm_slot_t *s = slot_of_app(app);
    if (s && s->rt) (void)wasm_call(s, W_SERVICE, NULL, 0);
    if (s) {
        /* radar-plan §2.3/§2.4: an app's kept bodies and maps go 15 min off the glass. */
        const int64_t now = esp_timer_get_time();
        /* the app carousel over it is not leaving (owner, 2026-11-21): it keeps its kept bodies
         * and its ready map views there, unless the glass region runs short (glass_reclaim) */
        const bool covered = !s->on_glass && orb_app_covered(app);
        if (!s->on_glass && !covered && s_room_us && now - s_room_us < ROOM_HOLD_US) {
            if (orb_blob_used(slot_index(s)) && !orb_blob_shed(slot_index(s))) orb_blob_free_all(slot_index(s));
            orb_map_drop(slot_index(s));
        }
        orb_blob_service(slot_index(s));             /* §7: what the card worker finished */
        orb_blob_note_glass(slot_index(s), s->on_glass || covered, now);
        orb_map_note_glass(slot_index(s), s->on_glass, covered, now);
        /* gal2-3: the photo viewer follows the glass like the blob/map trio;
         * the per-slot poll pass is what swaps planes (the seam never
         * swaps on its own). */
        orb_photos_service(slot_index(s));
        orb_photos_note_glass(slot_index(s), s->on_glass);
        /* §71.5: a photo app coming onto the glass rebuilds the engine's index from its own
         * folder at once, not at its first bind. Per tick: one mask test for an app without the
         * permission, one strcmp for the owner; never the broker's gate (it counts and logs). */
        if (s->on_glass && (orb_svc_grants(app) & (1u << CAP_PHOTOS)) &&
            !orb_photo_owner_is(app->slug))
            (void)orb_photo_use(app->slug);
    }
}

static void beat_cb(lv_timer_t *t)
{
    wasm_slot_t *s = lv_timer_get_user_data(t);
    if (!s || !s->rt || !s->on_glass) return;
    uint32_t a = lv_tick_get();
    const void *argv[1] = { &a };
    (void)wasm_call(s, W_TICK, argv, 1);
}

/* The beat landing for a caller that drives its own frame clock (the dial's stage
 * runs the clock's tick from the frame scheduler, not from the shim's timer). */
void orb_wasm_tick(orb_app_t *app, uint32_t now_ms)
{
    wasm_slot_t *s = slot_of_app(app);
    if (!s || !s->rt) return;
    uint32_t a = now_ms;
    const void *argv[1] = { &a };
    (void)wasm_call(s, W_TICK, argv, 1);
}

/* ---- the option page: the OS draws it from the app's schema (§57) -------------
 *
 * The app declares its settings in app.json and the container carries the schema;
 * orb_app.c parsed it into app->ui. The page's rows are the settings shown on the
 * dial, in the manifest's order: a multi is a group whose items are its choices, and
 * when a setting is the hub's alone a last row says where it is. Values read from the
 * settings mirror and write through it (mirror_post, on the jobs worker), so the app
 * hears the change as it hears any other: orb_cfg_gen moves. The guest writes no page
 * code and answers no row. */

#define PAGE_MAX 64                      /* 16 settings, a multi's 16 choices each, the note */
enum { PG_SET = 0, PG_GROUP, PG_ITEM, PG_HUB };
typedef struct { uint8_t kind, row, choice; } page_row_t;

static int page_rows(const orb_app_t *app, page_row_t *out)
{
    const orb_setui_t *ui = app ? app->ui : NULL;
    if (!ui) return 0;
    int n = 0;
    bool hub_only = false;
    for (int i = 0; i < ui->n && n < PAGE_MAX; i++) {
        const orb_setui_row_t *r = &ui->row[i];
        if (!(r->show & ORB_SETUI_DIAL)) { hub_only |= (r->show & ORB_SETUI_HUB) != 0; continue; }
        if (r->type == ORB_SETUI_MULTI) {
            out[n++] = (page_row_t){ PG_GROUP, (uint8_t)i, 0 };
            for (int c = 0; c < r->n_choices && n < PAGE_MAX; c++)
                out[n++] = (page_row_t){ PG_ITEM, (uint8_t)i, (uint8_t)c };
        } else out[n++] = (page_row_t){ PG_SET, (uint8_t)i, 0 };
    }
    if (hub_only && n < PAGE_MAX) out[n++] = (page_row_t){ PG_HUB, 0, 0 };
    return n;
}

static bool page_at(orb_app_t *app, int idx, page_row_t *pr)
{
    page_row_t rows[PAGE_MAX];
    const int n = page_rows(app, rows);
    if (idx < 0 || idx >= n) return false;
    *pr = rows[idx];
    return true;
}

/* The mirror's entry for a schema row: its index in the settings table, by id. */
static int page_cfg(wasm_slot_t *s, const orb_setui_row_t *r)
{
    if (!s || !s->app) return -1;
    mirror_sync(s);
    if (!s->cfg) mirror_load(s);
    return mirror_find(s, r->id, false);
}

static int page_dist(void)
{
    orb_units_t u;
    orb_units_get(&u);
    return u.dist;
}

static int wasm_opt_count(orb_app_t *app)
{
    page_row_t rows[PAGE_MAX];
    return page_rows(app, rows);
}

static orb_opt_kind_t wasm_opt_kind(orb_app_t *app, int idx)
{
    page_row_t pr;
    if (!page_at(app, idx, &pr)) return OPT_ROW;
    return pr.kind == PG_GROUP ? OPT_GROUP : pr.kind == PG_ITEM ? OPT_ITEM : OPT_ROW;
}

static const char *wasm_opt_label(orb_app_t *app, int idx)
{
    wasm_slot_t *s = slot_of_app(app);
    page_row_t pr;
    if (!s || !page_at(app, idx, &pr)) return "";
    if (pr.kind == PG_HUB) return "More on Orb Manager";
    const orb_setui_row_t *r = &app->ui->row[pr.row];
    if (pr.kind == PG_ITEM) {
        snprintf(s->label, REPLY_MAX, "%s", orb_setui_choice(app->ui, r, pr.choice, page_dist()));
        return s->label;
    }
    return r->label;
}

/* A stored value as the row shows it; a multi's item reads its own bit. */
static const char *page_text(orb_app_t *app, wasm_slot_t *s, const page_row_t *pr, int32_t v)
{
    const orb_setui_row_t *r = &app->ui->row[pr->row];
    if (pr->kind == PG_ITEM) snprintf(s->value, REPLY_MAX, "%s", (v >> pr->choice) & 1 ? "on" : "off");
    else orb_setui_value(app->ui, r, v, page_dist(), s->value, REPLY_MAX);
    return s->value;
}

static const char *wasm_opt_value(orb_app_t *app, int idx)
{
    wasm_slot_t *s = slot_of_app(app);
    page_row_t pr;
    if (!s || !page_at(app, idx, &pr) || pr.kind == PG_HUB) return "";
    const int i = page_cfg(s, &app->ui->row[pr.row]);
    return i < 0 ? "" : page_text(app, s, &pr, s->cfg[i].v);
}

/* The knob edits a row in its own steps: 0..n over min..max for a number, the choices
 * for an enum and a toggle (wrapping), off and on for a multi's item, and the specials
 * then the palette then "custom" for a colour (§64.2: it never edits raw hex). */
static bool wasm_opt_edit(orb_app_t *app, int idx, orb_opt_edit_t *e)
{
    wasm_slot_t *s = slot_of_app(app);
    page_row_t pr;
    if (!s || !page_at(app, idx, &pr) || pr.kind == PG_HUB || pr.kind == PG_GROUP) return false;
    const orb_setui_row_t *r = &app->ui->row[pr.row];
    const int i = page_cfg(s, r);
    if (i < 0) return false;
    const int32_t v = s->cfg[i].v;
    if (pr.kind == PG_ITEM) {
        *e = (orb_opt_edit_t){ .min = 0, .max = 1, .value = (v >> pr.choice) & 1, .step_max = 1, .wrap = true };
    } else if (r->type == ORB_SETUI_INT || r->type == ORB_SETUI_NUMBER) {
        const int32_t st = r->step > 0 ? r->step : 1;
        *e = (orb_opt_edit_t){ .min = 0, .max = (r->max - r->min) / st, .value = (v - r->min) / st,
                               .step_max = 10, .wrap = false };
    } else if (r->type == ORB_SETUI_COLOR) {
        const int p = orb_setui_color_pos(r, v);
        *e = (orb_opt_edit_t){ .min = r->min, .max = r->max, .value = p < 0 ? r->max : p,
                               .step_max = 1, .wrap = true };
    } else {
        *e = (orb_opt_edit_t){ .min = r->min, .max = r->max, .value = v, .step_max = 1, .wrap = true };
    }
    return true;
}

/* An edit's position back to the value the table stores. */
static int32_t page_store(orb_app_t *app, wasm_slot_t *s, const page_row_t *pr, int32_t v)
{
    const orb_setui_row_t *r = &app->ui->row[pr->row];
    const int i = page_cfg(s, r);
    const int32_t cur = i < 0 ? 0 : s->cfg[i].v;
    if (pr->kind == PG_ITEM) return v ? cur | (1 << pr->choice) : cur & ~(1 << pr->choice);
    if (r->type == ORB_SETUI_COLOR) return orb_setui_color_val(r, v, cur);
    if (r->type == ORB_SETUI_INT || r->type == ORB_SETUI_NUMBER)
        return r->min + v * (r->step > 0 ? r->step : 1);
    return v;
}

static const char *wasm_opt_fmt(orb_app_t *app, int idx, int32_t v)
{
    wasm_slot_t *s = slot_of_app(app);
    page_row_t pr;
    if (!s || !page_at(app, idx, &pr) || pr.kind == PG_HUB) return "";
    return page_text(app, s, &pr, pr.kind == PG_ITEM ? (v ? 1 << pr.choice : 0) : page_store(app, s, &pr, v));
}

static void wasm_opt_set(orb_app_t *app, int idx, int32_t v)
{
    wasm_slot_t *s = slot_of_app(app);
    page_row_t pr;
    if (!s || !page_at(app, idx, &pr) || pr.kind == PG_HUB || pr.kind == PG_GROUP) return;
    const int i = page_cfg(s, &app->ui->row[pr.row]);
    if (i < 0) return;
    const int32_t sv = page_store(app, s, &pr, v);
    const orb_setting_desc_t *d = &app->settings[i];
    if (d->type == ORB_SET_TOGGLE ? (sv != 0 && sv != 1) : (sv < d->min || sv > d->max)) return;
    if (s->cfg[i].v == sv) return;
    s->cfg[i].v = sv;
    s->cfg_local++;                      /* the guest's orb_cfg_gen moves: it re-reads */
    (void)mirror_post(s, i, false, sv, NULL);
}

static void wasm_opt_sel(orb_app_t *app, int idx)
{
    (void)app; (void)idx;                /* every row the knob does not edit is a note */
}

/* §58: the hub row says what lives on the hub, by name, in a box over the list: the
 * owner asked to be told, not left wondering why a press did nothing. The labels are
 * the hub-only settings', in manifest order; past what fits, a count. */
static const char *wasm_opt_note(orb_app_t *app, int idx)
{
    static char note[200];
    page_row_t pr;
    if (!page_at(app, idx, &pr) || pr.kind != PG_HUB || !app->ui) return NULL;
    /* Up to four names, "A, B and C"; past that, "A, B, C, D and 2 more". */
    const char *nm[4];
    int named = 0, hub = 0;
    for (int i = 0; i < app->ui->n; i++) {
        const orb_setui_row_t *r = &app->ui->row[i];
        if ((r->show & ORB_SETUI_DIAL) || !(r->show & ORB_SETUI_HUB)) continue;
        if (named < 4) nm[named++] = r->label;
        hub++;
    }
    char names[140] = "";
    for (int k = 0; k < named; k++) {
        const size_t len = strlen(names);
        const char *sep = k == 0 ? "" : (k == named - 1 && hub == named) ? " and " : ", ";
        snprintf(names + len, sizeof names - len, "%s%s", sep, nm[k]);
    }
    if (hub > named) {
        const size_t len = strlen(names);
        snprintf(names + len, sizeof names - len, " and %d more", hub - named);
    }
    snprintf(note, sizeof note, "%s %s set in Orb Manager, on this orb's App settings page.",
             names, hub == 1 ? "is" : "are");
    return note;
}

static void wasm_opt_arm(orb_app_t *app, bool armed)
{
    wasm_slot_t *s = slot_of_app(app);
    if (armed && s && s->app) { s->cfg_stale = true; mirror_sync(s); }   /* fresh values */
}

/* Named (not static) and `extern`-declared in the header so orb_app.c's behaviour
 * table can reference it in a file-scope initializer. It is read-only data, and the
 * registry reaches it through orb_app_behaviour_iface() by kind, never by this name. */
const orb_app_iface_t orb_wasm_iface = {
    .init      = wasm_init,
    .activate  = wasm_activate,
    .screen    = wasm_screen,
    .suspend   = wasm_suspend,
    .resume    = wasm_resume,
    .show      = wasm_show,
    .input     = wasm_input,
    .push      = wasm_push,
    .armed     = wasm_armed,
    .set_armed = wasm_set_armed,
    .service   = wasm_service,
    .opt_count = wasm_opt_count,
    .opt_kind  = wasm_opt_kind,
    .opt_label = wasm_opt_label,
    .opt_value = wasm_opt_value,
    .opt_sel   = wasm_opt_sel,
    .opt_arm   = wasm_opt_arm,
    .opt_edit  = wasm_opt_edit,
    .opt_fmt   = wasm_opt_fmt,
    .opt_set   = wasm_opt_set,
    .opt_note  = wasm_opt_note,
};

/* ---- lifecycle ----------------------------------------------------------- */

/* F26: the engine half of a load, handed to the guest stack (engine_run). The record is the
 * caller's (its own stack); xload_fn reaches it through s_xarg and writes back where it
 * stopped, and orb_wasm_load cleans up on its own stack from that. */
enum {
    XL_OK = 0, XL_PARSE, XL_RUNTIME, XL_LIMIT, XL_LOAD, XL_BIND,
    XL_EXPORT_MISSING, XL_EXPORT_BROKEN,
};
typedef struct {
    wasm_slot_t *s;
    uint32_t     len;
    uint32_t     mem_cap;
    int          stage;
    int          fn_i;       /* the export a stage names */
    M3Result     r;
} xload_t;
static void xload_fn(void);

esp_err_t orb_wasm_load(int slot, const orbapp_hdr_t *hdr,
                        const uint8_t *bytes, uint32_t len)
{
    s_load_why[0] = '\0';
    if (slot < 0 || slot >= WASM_N_SLOTS || !hdr || !bytes || !len)
        return ESP_ERR_INVALID_ARG;
    if (s_slot[slot].rt) return ESP_ERR_INVALID_STATE;   /* already resident */

    orb_wasm_plan_t plan = orb_wasm_plan(hdr);
    if (!plan.load) {
        ESP_LOGW(TAG, "slot %d refused: %s", slot, plan.why);
        return ESP_ERR_INVALID_SIZE;
    }

    wasm_slot_t *s = &s_slot[slot];

    /* m3 parses lazily and keeps a pointer into the image, so the bytes must outlive
     * the module — copy into PSRAM we own and free at slot_release, the same reason the
     * art bank and settings scratch are heap and not stack. */
    s->code = heap_caps_malloc(len, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!s->code) return ESP_ERR_NO_MEM;
    memcpy(s->code, bytes, len);

    s->env = m3_NewEnvironment();
    if (!s->env) { slot_release(s); return ESP_ERR_NO_MEM; }

    /* F26: everything from the parse to the last export runs on the guest stack
     * (engine_run); this task's own stack only reads the answer and cleans up. */
    xload_t job = { .s = s, .len = len, .mem_cap = plan.mem_cap, .stage = XL_PARSE,
                    .fn_i = -1, .r = m3Err_none };
    const char *nostack = engine_run(xload_fn, &job);
    if (nostack) {
        ESP_LOGW(TAG, "slot %d: %s", slot, nostack);
        snprintf(s_load_why, sizeof s_load_why, "%s", nostack);
        m3_FreeEnvironment(s->env); s->env = NULL;
        slot_release(s); return ESP_ERR_NO_MEM;
    }
    const M3Result r = job.r;
    switch (job.stage) {
    case XL_PARSE:
        ESP_LOGW(TAG, "slot %d: module would not parse: %s", slot, r);
        m3_FreeEnvironment(s->env); s->env = NULL; s->mod = NULL;
        slot_release(s); return ESP_FAIL;
    case XL_RUNTIME:
        m3_FreeModule(s->mod); s->mod = NULL; slot_release(s); return ESP_ERR_NO_MEM;
    case XL_LIMIT:
        slot_release(s); return ESP_ERR_INVALID_SIZE;
    case XL_LOAD:
        ESP_LOGW(TAG, "slot %d: module would not load: %s", slot, r);
        snprintf(s_load_why, sizeof s_load_why, "the engine would not load its code: %s", r);
        slot_release(s); return ESP_FAIL;
    case XL_BIND:
        ESP_LOGW(TAG, "slot %d: import bind failed: %s", slot, r);
        slot_release(s); return ESP_FAIL;
    case XL_EXPORT_MISSING:
        ESP_LOGW(TAG, "slot %d: required export \"%s\" missing",
                 slot, s_entries[job.fn_i].export_name);
        snprintf(s_load_why, sizeof s_load_why, "its code has no %s entry point",
                 s_entries[job.fn_i].export_name);
        slot_release(s); return ESP_FAIL;
    case XL_EXPORT_BROKEN:
        /* An export that is there and will not compile — past the validator's nesting
         * bound, say — refuses the whole module, required or not: skipping it would load
         * an app that silently never ticks. */
        ESP_LOGW(TAG, "slot %d: export \"%s\" would not compile: %s",
                 slot, s_entries[job.fn_i].export_name, r);
        snprintf(s_load_why, sizeof s_load_why, "its %s would not compile: %s",
                 s_entries[job.fn_i].export_name, r);
        slot_release(s); return ESP_FAIL;
    case XL_OK:
    default:
        break;
    }
    /* The restart's own copy of what made this instance: the header it was given and the
     * length of the code, so a reload needs no flash read (the image is already here). */
    s->hdr = *hdr;
    s->code_len = len;
    ESP_LOGI(TAG, "slot %d: wasm module resident (%u B code, cap %u B mem)",
             slot, (unsigned)len, (unsigned)plan.mem_cap);
    return ESP_OK;
}

/* The engine half of orb_wasm_load, on the guest stack. Only m3 calls and the import table
 * live here: no flash, no NVS, no slot_release (that is the caller's, on its own stack). */
static void xload_fn(void)
{
    xload_t *const job = s_xarg;
    wasm_slot_t *s = job->s;
    job->stage = XL_PARSE;
    M3Result r = m3_ParseModule(s->env, &s->mod, s->code, job->len);
    if (r) { job->r = r; return; }

    job->stage = XL_RUNTIME;
    s->rt = m3_NewRuntime(s->env, ORB_WASM_STACK_BYTES, s);   /* userdata = this slot */
    if (!s->rt) return;

    /* D27 at the engine: arm the ceiling BEFORE LoadModule instantiates memory, so a
     * module that would grow past what the manifest declared (and past what this dial
     * allows) fails to load rather than allocating past the owner's consent. */
    job->stage = XL_LIMIT;
    if (m3_SetResourceLimit(s->rt, c_m3Limit_MemoryBytes, job->mem_cap)) return;

    job->stage = XL_LOAD;
    r = m3_LoadModule(s->rt, s->mod);          /* takes s->mod either way */
    if (r) { job->r = r; return; }

    /* Link AFTER Load: m3_LinkRawFunction throws moduleNotLinked on a module whose
     * runtime pointer is still NULL (m3_bind.c:134 — caught on the bench 2026-10-21,
     * where the pre-load bind refused every module). The pointer is valid to use here;
     * it is the runtime's from this line, and slot_release frees it as part of the
     * runtime, so it is NULLed the moment the link lands. */
    job->stage = XL_BIND;
    M3Result br = bind_imports(s->mod);
    s->mod = NULL;                             /* now owned by the runtime */
    if (br) { job->r = br; return; }

    /* Resolve the entry points, which is where wasm3 compiles them. A missing required
     * export (the init), or an export that will not compile, releases the whole instance:
     * a half-resolved module misbehaves on the first beat, which is worse than one that
     * never ran. */
    for (int i = 0; i < W_COUNT; i++) {
        IM3Function f = NULL;
        M3Result fr = m3_FindFunction(&f, s->rt, s_entries[i].export_name);
        if (fr || !f) {
            job->fn_i = i;
            job->r = fr;
            if (fr && fr != m3Err_functionLookupFailed) { job->stage = XL_EXPORT_BROKEN; return; }
            if (s_entries[i].required) { job->stage = XL_EXPORT_MISSING; return; }
            continue;
        }
        s->fn[i] = f;
    }
    job->stage = XL_OK;
}

void orb_wasm_unload(int slot)
{
    if (slot >= 0 && slot < WASM_N_SLOTS) slot_release(&s_slot[slot]);
}

bool orb_wasm_loaded(int slot)
{
    return slot >= 0 && slot < WASM_N_SLOTS && s_slot[slot].rt != NULL;
}

/* The registry sets the row this instance answers to, so an import can hand the broker
 * its caller. orb_app_install's load rung (P7.4) calls this right after every
 * orb_wasm_load that succeeds, at boot. */
void orb_wasm_bind_app(int slot, orb_app_t *app)
{
    if (slot < 0 || slot >= WASM_N_SLOTS) return;
    s_slot[slot].app = app;
    /* The caller is on an internal stack (the boot ladder), which is where an
     * NVS read may happen; a guest's network request answers from this copy. */
    if (app && app->slug && (orb_svc_grants(app) & (1u << CAP_NET)))   /* not the counting gate */
        orb_app_cred_preload(app);
}
