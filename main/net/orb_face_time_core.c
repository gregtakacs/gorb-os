/* orb_face_time_core.c — the T5 face-time meter, pure (see orb_face_time_core.h). */
#include "orb_face_time_core.h"

#include <string.h>

static bool id_ok(const char *s)
{
    size_t n = 0;
    for (; s && s[n]; n++) {
        const char c = s[n];
        if (n >= ORB_FACE_ID_MAX) return false;
        if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_' || c == '-')) return false;
    }
    return n > 0;
}

const char *orb_face_showing(const orb_face_view_t *v)
{
    if (!v) return NULL;
    if (!v->app_slug || !v->app_is_app || v->covered) return NULL;
    /* its OWN app: the drawn theme belongs to the app on the glass (a clock theme still
     * bound while flights shows accrues nothing) */
    if (!v->live_slug || !v->stem || strcmp(v->app_slug, v->live_slug)) return NULL;
    /* awake: dimmed counts, a level of 0 is a dark glass */
    if ((v->dimmed ? v->dim_pct : v->lit_pct) == 0) return NULL;
    return v->stem;
}

void orb_face_init(orb_face_t *f)
{
    memset(f, 0, sizeof *f);
    f->day = -1;
}

/* The row for id, moved to the front (newest shown); a new id takes the front and pushes the
 * oldest-shown row out of a full table. */
static orb_face_ent_t *touch(orb_face_t *f, const char *id)
{
    int k = 0;
    while (k < f->n && strcmp(f->e[k].id, id)) k++;
    orb_face_ent_t row;
    if (k < f->n) {
        row = f->e[k];
    } else {
        memset(&row, 0, sizeof row);
        strncpy(row.id, id, ORB_FACE_ID_MAX);
        if (f->n < ORB_FACE_MAX) f->n++;
        k = f->n - 1;                       /* full: the last row is the one that goes */
    }
    memmove(&f->e[1], &f->e[0], (size_t)k * sizeof f->e[0]);
    f->e[0] = row;
    return &f->e[0];
}

static void credit(orb_face_t *f, const char *id, uint32_t dt)
{
    orb_face_ent_t *e = touch(f, id);
    e->ms += dt;                            /* dt <= GAP and ms <= a day: no overflow */
    if (e->ms > ORB_FACE_DAY_MS) e->ms = ORB_FACE_DAY_MS;
}

void orb_face_tick(orb_face_t *f, uint32_t now_ms, bool synced, int64_t utc_s, const char *id)
{
    if (!synced || utc_s < 0) { f->on = false; return; }
    const int64_t day = utc_s / ORB_FACE_DAY_S;
    if (f->day >= 0 && day < f->day) { f->on = false; return; }   /* stepped back: wait */

    uint32_t dt = now_ms - f->at_ms;        /* unsigned: an uptime wrap is a short interval */
    if (dt > ORB_FACE_GAP_MS) dt = ORB_FACE_GAP_MS;
    if (day != f->day) {                    /* a new UTC day (or the first synced tick) */
        const bool carry = f->on && f->day >= 0;
        f->n = 0;
        f->day = day;
        /* the interval that crossed midnight: only its part after midnight is today's */
        const uint32_t since = (uint32_t)(utc_s % ORB_FACE_DAY_S) * 1000u;
        if (carry && dt > since) dt = since;
        if (carry && dt) credit(f, f->cur, dt);
    } else if (f->on && dt) {
        credit(f, f->cur, dt);
    }

    f->at_ms = now_ms;
    f->on = id_ok(id);
    if (f->on) {
        strncpy(f->cur, id, ORB_FACE_ID_MAX);
        f->cur[ORB_FACE_ID_MAX] = '\0';
        touch(f, id);                       /* shown now: newest-first by last shown */
    } else {
        f->cur[0] = '\0';
    }
}

int32_t orb_face_secs(const orb_face_t *f, const char *id, bool synced, int64_t utc_s)
{
    if (!synced || utc_s < 0) return -1;
    const int64_t day = utc_s / ORB_FACE_DAY_S;
    if (f->day >= 0 && day < f->day) return -1;
    if (day != f->day || !id) return 0;     /* a day with no tick yet: nothing shown in it */
    for (int k = 0; k < f->n; k++)
        if (!strcmp(f->e[k].id, id)) return (int32_t)(f->e[k].ms / 1000u);   /* ms <= a day */
    return 0;
}
