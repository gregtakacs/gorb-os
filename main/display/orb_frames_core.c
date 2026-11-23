/* orb_frames_core.c — see orb_frames_core.h. Host-pure: tools/host_frames_test.py. */
#include "orb_frames_core.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int orb_frames_parse_ms(const char *arg, uint32_t *ms, bool *capped)
{
    if (!arg || !arg[0]) return -1;
    uint32_t v = 0;
    size_t i;
    for (i = 0; arg[i]; i++) {
        if (arg[i] < '0' || arg[i] > '9' || i >= 9) return -2;
        v = v * 10u + (uint32_t)(arg[i] - '0');
    }
    if (v == 0) return -2;
    *capped = v > ORB_FRAMES_MS_MAX;
    *ms = *capped ? ORB_FRAMES_MS_MAX : v;
    return 0;
}

uint32_t orb_frames_cap_for(uint32_t ms)
{
    return (uint32_t)(((uint64_t)ms * ORB_FRAMES_FPS_ROOM + 999u) / 1000u) + 16u;
}

void orb_frames_begin(orb_frames_run_t *r, uint32_t *buf, uint32_t cap, int64_t t0, uint32_t ms)
{
    memset(r, 0, sizeof *r);
    r->iv = buf;
    r->cap = buf ? cap : 0;
    r->t0 = t0;
    r->end = t0 + (int64_t)ms * 1000;
}

void orb_frames_rec(orb_frames_run_t *r, int64_t t)
{
    if (t < r->t0 || t >= r->end) return;
    r->frames++;
    if (r->prev) {
        const int64_t d = t - r->prev;
        const uint32_t iv = d < 0 ? 0u : d > (int64_t)UINT32_MAX ? UINT32_MAX : (uint32_t)d;
        if (r->n < r->cap) r->iv[r->n++] = iv;
        else r->over++;
    }
    r->prev = t;
}

bool orb_frames_due(const orb_frames_run_t *r, int64_t now) { return now >= r->end; }

uint32_t orb_frames_left_ms(const orb_frames_run_t *r, int64_t now)
{
    return now >= r->end ? 0u : (uint32_t)((r->end - now + 999) / 1000);
}

uint32_t orb_frames_pct(const uint32_t *sorted, uint32_t n, uint32_t pct)
{
    if (n == 0) return 0;
    if (pct > 100) pct = 100;
    uint64_t rank = ((uint64_t)pct * n + 99u) / 100u;   /* ceil(pct/100 * n), 1-based */
    if (rank < 1) rank = 1;
    return sorted[rank - 1];
}

static int cmp_u32(const void *a, const void *b)
{
    const uint32_t x = *(const uint32_t *)a, y = *(const uint32_t *)b;
    return x < y ? -1 : x > y;
}

void orb_frames_finish(orb_frames_run_t *r, int64_t now, orb_frames_stats_t *s)
{
    memset(s, 0, sizeof *s);
    const int64_t stop = now < r->end ? now : r->end;
    s->window_us = stop > r->t0 ? (uint32_t)(stop - r->t0) : 0u;
    s->frames = r->frames;
    s->intervals = r->n;
    s->over = r->over;
    s->fps = s->window_us ? (double)r->frames * 1e6 / (double)s->window_us : 0.0;
    if (r->n == 0) return;
    qsort(r->iv, r->n, sizeof r->iv[0], cmp_u32);
    uint64_t sum = 0;
    for (uint32_t i = 0; i < r->n; i++) sum += r->iv[i];
    s->mean_us = (uint32_t)((sum + r->n / 2) / r->n);
    s->p50_us = orb_frames_pct(r->iv, r->n, 50);
    s->p95_us = orb_frames_pct(r->iv, r->n, 95);
    s->max_us = r->iv[r->n - 1];
}

int orb_frames_json(char *b, size_t n, const orb_frames_stats_t *s)
{
    return snprintf(b, n,
                    "\"window_ms\":%u,\"frames\":%u,\"fps\":%.2f,\"frame_mean_us\":%u,"
                    "\"frame_p50_us\":%u,\"frame_p95_us\":%u,\"frame_max_us\":%u,"
                    "\"intervals\":%u,\"dropped\":%u",
                    (unsigned)(s->window_us / 1000u), (unsigned)s->frames, s->fps,
                    (unsigned)s->mean_us, (unsigned)s->p50_us, (unsigned)s->p95_us,
                    (unsigned)s->max_us, (unsigned)s->intervals, (unsigned)s->over);
}
