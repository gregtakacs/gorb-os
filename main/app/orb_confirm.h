/* orb_confirm.h — the physical-knob confirm ask (K1 step 2, docs/specs/k1-2-ota.md).
 *
 * One question, one answer, one knob: a caller (the OTA handler today) asks the
 * owner to allow something the version order cannot decide alone, the menu paints
 * a card over whatever was on the glass, and the ENCODER ITSELF answers — a press
 * allows, a turn or a long press cancels. Injected events never reach the card
 * (input_router latches the physical values before the injection fold), so the
 * answer is always a hand, not an HTTP call.
 *
 * The state lives in orb_confirm_core.c: pure C99, no ESP-IDF include, host-tested
 * by tools/host_confirm_test.py with the monotonic microsecond clock passed in.
 * orb_confirm.c wraps it in the FreeRTOS glue: the asking task blocks on a task
 * notification, and the LVGL task polls and answers through the card.
 */
#ifndef ORB_CONFIRM_H
#define ORB_CONFIRM_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define ORB_CONFIRM_WAIT_MS 60000        /* the handler's standard patience */
#define ORB_CONFIRM_TITLE_MAX 15         /* chars, NUL excluded */
#define ORB_CONFIRM_BODY_MAX  160

typedef enum {
    ORB_CONFIRM_YES = 1,     /* the knob was pressed */
    ORB_CONFIRM_NO,          /* turned or long-pressed: the ask was refused */
    ORB_CONFIRM_TIMEOUT,     /* nobody answered in time */
    ORB_CONFIRM_BUSY,        /* refused at once: one ask at a time */
    ORB_CONFIRM_BAD          /* refused at once: the ask itself was malformed (a title over
                              * ORB_CONFIRM_TITLE_MAX, a body over ORB_CONFIRM_BODY_MAX, empty or
                              * non-ASCII). Never the owner's no: nobody saw a card (v1.9.9
                              * bench B2: a 16-char title read as a turned knob) */
} orb_confirm_t;

/* ------------------------------------------------------------------------- */
/* The pure core (orb_confirm_core.c). Every time is monotonic microseconds  */
/* from the CALLER — the core reads no clock, which is what makes it testable. */
/* ------------------------------------------------------------------------- */

typedef enum {
    ORB_CONFIRM_CORE_IDLE = 0,   /* no ask in flight                          */
    ORB_CONFIRM_CORE_PENDING,    /* asked, waiting, deadline armed            */
    ORB_CONFIRM_CORE_YES,        /* answered yes, waiting for the asker       */
    ORB_CONFIRM_CORE_NO,         /* answered no,  "      "                    */
    ORB_CONFIRM_CORE_TIMEOUT     /* deadline passed,  "      "                */
} orb_confirm_core_state_t;

typedef struct {
    int   state;                        /* orb_confirm_core_state_t          */
    char  title[ORB_CONFIRM_TITLE_MAX + 1];
    char  body[ORB_CONFIRM_BODY_MAX + 1];
    int64_t deadline_us;                /* valid in PENDING only             */
    /* F5 (v1.9.16c bench): the glass after a yes. An ask made with keep set wants the glass
     * left on home when the owner says yes (its asker parks the glass there next), not handed
     * back to the screen the card pulled it from. These three outlive consume: the card's
     * exit, on the LVGL task, may land before or after the asker collects its answer. */
    bool  keep;                         /* this ask keeps the glass on a yes */
    bool  kept;                         /* answered yes with keep: the exit stays home */
    bool  off;                          /* the card's exit has run for this ask */
} orb_confirm_core_t;

void orb_confirm_core_init(orb_confirm_core_t *s);
/* 0 = asked (idle -> pending); -1 = busy (an ask is already pending; the
 * caller keeps its answer) — and -2 for a malformed ask (too long, empty or
 * non-printable-ASCII), which never arms. title/body are copied. */
int  orb_confirm_core_ask(orb_confirm_core_t *s, const char *title, const char *body,
                          int64_t now_us, int64_t timeout_us);
/* Advances time: a pending ask past its deadline becomes TIMEOUT. Returns the
 * state after the reap. TIMEOUT/YES/NO stick until core_consume(). */
int  orb_confirm_core_poll(orb_confirm_core_t *s, int64_t now_us);
/* The card's answer. An answer after the deadline, and any answer with nothing
 * pending, is ignored. */
void orb_confirm_core_answer(orb_confirm_core_t *s, bool yes, int64_t now_us);
/* The asker takes its result and returns to idle; the result is ignored if the
 * state is not an ended one. Returns the state it consumed. */
int  orb_confirm_core_consume(orb_confirm_core_t *s);
/* Time left in PENDING, microseconds, floored at 0; 0 in every other state. */
int64_t orb_confirm_core_left_us(const orb_confirm_core_t *s, int64_t now_us);
/* F5: mark the ask just armed as one whose yes keeps the glass (no-op unless PENDING). */
void orb_confirm_core_keep(orb_confirm_core_t *s);
/* F5: the card's exit. Records that the card is off the glass and answers whether the exit
 * must stay on home (true only once, for an ask made with keep that was answered yes). */
bool orb_confirm_core_card_off(orb_confirm_core_t *s);

/* ------------------------------------------------------------------------- */
/* The FreeRTOS glue (orb_confirm.c)                                          */
/* ------------------------------------------------------------------------- */

/* Blocks the CALLING task (never the LVGL task: returns ORB_CONFIRM_BUSY if called
 * from it) until the physical knob answers or timeout_ms passes. One ask at a
 * time: a second caller gets ORB_CONFIRM_BUSY at once. title <= 15 chars, body
 * <= 160 chars, ASCII; copied. */
orb_confirm_t orb_confirm_ask(const char *title, const char *body, uint32_t timeout_ms);

/* F5 (v1.9.16c bench): an ask whose yes keeps the glass. The OTA's own question: on a yes the
 * card does not hand the glass back to the screen it pulled it from (the clock, whose first
 * frame then raced the update's park and lost: the park's leftover request put Settings up
 * for the whole transfer); it leaves the glass on home for the asker, which parks it there
 * at once and draws its progress card. Returns only once the card's exit has run (bounded,
 * ORB_CONFIRM_OFF_WAIT_MS), so the asker never parks under a card still on the glass.
 * *took (may be NULL) says the card pulled the glass off another entry: that entry, not
 * home, is where the asker's unpark goes back (input_router_shell_back()). Every other
 * answer behaves exactly as orb_confirm_ask(). */
#define ORB_CONFIRM_OFF_WAIT_MS 1000
orb_confirm_t orb_confirm_ask_keep(const char *title, const char *body, uint32_t timeout_ms,
                                   bool *took);
/* LVGL side, the card's exit: tells a waiting keep-asker the card is off and whether it had
 * pulled the glass off another entry; returns true when the exit must stay on home. */
bool orb_confirm_card_off(bool took);

/* BF §16: a notice, not a question — the same card and the same one-at-a-time rule, shown for
 * at most timeout_ms; any answer (or the time) puts it away and nobody acts on it. Blocks the
 * caller like an ask; ORB_CONFIRM_BUSY at once when another card holds the glass. */
orb_confirm_t orb_confirm_notice(const char *title, const char *body, uint32_t timeout_ms);
/* True while the card up is a notice (the menu says how to put it away, not allow/cancel). */
bool orb_confirm_is_notice(void);
#define ORB_CONFIRM_W_NOTICE_HINT "press or turn: close"

/* LVGL task side, for the menu's card: */
bool orb_confirm_pending(const char **title, const char **body, uint32_t *left_ms);
void orb_confirm_answer(bool yes);   /* from the card; no-op when nothing is pending */

/* Integration (ki-1): the other cards' guard. `enter` is called by orb_confirm_ask BEFORE it
 * takes its own lock and returns true when another card (a pairing or a factory reset)
 * holds the glass; `leave` is called after the ask has armed (or refused) and released its own
 * lock. orb_net installs the pair: enter takes s_auth_mu and asks orb_auth_card_held, leave
 * gives s_auth_mu back. Lock order everywhere: s_auth_mu, then the confirm lock — never the
 * other way round. NULL hooks (no guard installed) mean no other card can exist. */
void orb_confirm_install_guard(bool (*enter)(void), void (*leave)(void));
/* Integration (ki-1): true while an ask is in flight — armed and not yet consumed by its
 * asker (the card is up, or its answer is on its way back). Takes only the confirm lock, so a
 * caller holding s_auth_mu may call it (the lock order above). */
bool orb_confirm_busy(void);
/* F14: true when an ask made right now would answer ORB_CONFIRM_BUSY without arming — another
 * card (pairing, factory reset) holds the glass, an ask is already in flight, or the caller is
 * the LVGL task. Arms nothing and waits on nothing: a door whose reply must carry its first
 * decision (the LAN app install) asks this BEFORE it promises a card, then asks for real; a card
 * that arrives between the two is still answered BUSY by orb_confirm_ask. Takes the guard's lock
 * then the confirm lock, the ask's own order — so never call it holding the confirm lock. */
bool orb_confirm_would_busy(void);

#ifdef __cplusplus
}
#endif
#endif /* ORB_CONFIRM_H */
