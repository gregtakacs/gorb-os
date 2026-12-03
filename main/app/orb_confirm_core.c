/* orb_confirm_core.c — the confirm ask's state machine, pure (K1 step 2).
 *
 * idle -> pending(deadline) -> answered(yes|no) | timed out -> idle, with the
 * clock always handed in and never read: this file includes no ESP-IDF header,
 * so tools/host_confirm_test.py compiles it verbatim on gcc and drives every
 * edge — the timeout boundary, an answer after the deadline (ignored), the
 * busy second caller, and the trip back to idle for the next ask.
 *
 * orb_confirm.c owns an instance of this and the task plumbing around it; the
 * answers stick (answered -> consumed, timed out -> consumed) so the asking
 * task always gets to read the result it was blocked for, even if the card
 * already stepped off the glass the moment the deadline or the answer landed.
 */
#include "orb_confirm.h"

#include <string.h>

/* An ask word is printable ASCII only: the card folds its text through
 * menu_view's dial pass, and the OTA body echoes versions into JSON — both
 * stay honest with one rule here. Space and '~' are the ends of the band. */
static bool ascii_ok(const char *s, size_t cap)
{
    if (!s || !s[0]) return false;
    size_t n = 0;
    for (const char *p = s; *p; p++, n++) {
        if (n >= cap) return false;
        if ((unsigned char)*p < 0x20 || (unsigned char)*p > 0x7E) return false;
    }
    return true;
}

void orb_confirm_core_init(orb_confirm_core_t *s)
{
    s->state = ORB_CONFIRM_CORE_IDLE;
    s->title[0] = '\0';
    s->body[0] = '\0';
    s->deadline_us = 0;
    s->keep = s->kept = s->off = false;
}

int orb_confirm_core_ask(orb_confirm_core_t *s, const char *title, const char *body,
                         int64_t now_us, int64_t timeout_us)
{
    /* The reap runs first: an expired ask whose asker has not read its TIMEOUT
     * yet must not answer the new caller `busy` forever — the ask is over, the
     * state is only waiting to be collected. Same for an unread answer. */
    orb_confirm_core_poll(s, now_us);
    if (s->state == ORB_CONFIRM_CORE_PENDING) return -1;
    if (s->state != ORB_CONFIRM_CORE_IDLE) {
        /* An ENDED state (answered or timed out) that nobody collected means
         * the asker is gone — an httpd slot reset over a blocked upload. Its
         * result is spent; sweep it and let the new ask through, or one dead
         * handler would hold the door shut for the rest of the boot. */
        orb_confirm_core_consume(s);
    }
    if (!ascii_ok(title, ORB_CONFIRM_TITLE_MAX) || !ascii_ok(body, ORB_CONFIRM_BODY_MAX))
        return -2;

    /* Fixed-size copies, exactly cap bytes scanned: the buffers are the same
     * dimensions the validation just walked, so NUL always lands inside. */
    memcpy(s->title, title, strlen(title) + 1);
    memcpy(s->body, body, strlen(body) + 1);
    s->deadline_us = timeout_us > 0 ? now_us + timeout_us : now_us;
    s->state = ORB_CONFIRM_CORE_PENDING;
    s->keep = s->kept = s->off = false;      /* a fresh ask: no glass promise yet */
    return 0;
}

int orb_confirm_core_poll(orb_confirm_core_t *s, int64_t now_us)
{
    if (s->state == ORB_CONFIRM_CORE_PENDING && now_us >= s->deadline_us)
        s->state = ORB_CONFIRM_CORE_TIMEOUT;
    return s->state;
}

void orb_confirm_core_answer(orb_confirm_core_t *s, bool yes, int64_t now_us)
{
    /* Reap before deciding: the press that lands one microsecond after the
     * deadline is a hand on a card that is already gone — ignored, exactly as
     * a hand on no card at all. */
    orb_confirm_core_poll(s, now_us);
    if (s->state != ORB_CONFIRM_CORE_PENDING) return;   /* nothing pending: no-op */
    s->state = yes ? ORB_CONFIRM_CORE_YES : ORB_CONFIRM_CORE_NO;
    s->kept = yes && s->keep;                /* F5: only a hand's yes keeps the glass */
}

void orb_confirm_core_keep(orb_confirm_core_t *s)
{
    if (s->state == ORB_CONFIRM_CORE_PENDING) s->keep = true;
}

bool orb_confirm_core_card_off(orb_confirm_core_t *s)
{
    /* Once per ask: the flag is spent here, so a second exit (there is none today) or a
     * later ask's exit can never inherit this ask's yes. A timeout or a no never kept. */
    const bool k = s->kept;
    s->kept = false;
    s->off = true;
    return k;
}

int orb_confirm_core_consume(orb_confirm_core_t *s)
{
    const int was = s->state;
    if (was == ORB_CONFIRM_CORE_YES || was == ORB_CONFIRM_CORE_NO || was == ORB_CONFIRM_CORE_TIMEOUT) {
        s->title[0] = '\0';
        s->body[0] = '\0';
        s->deadline_us = 0;
        s->state = ORB_CONFIRM_CORE_IDLE;
    }
    return was;
}

int64_t orb_confirm_core_left_us(const orb_confirm_core_t *s, int64_t now_us)
{
    if (s->state != ORB_CONFIRM_CORE_PENDING) return 0;
    const int64_t left = s->deadline_us - now_us;
    return left > 0 ? left : 0;
}
