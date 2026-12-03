/* orb_pill_core.c — contract in orb_pill_core.h. */
#include "orb_pill_core.h"

#include <stddef.h>

bool orb_pill_inside(int x, int y, int w, int h)
{
    if (w <= 0 || h <= 0 || x < 0 || y < 0 || x >= w || y >= h) return false;
    /* twice the coordinates, so the half-pixel centres stay integers */
    const int r2 = h;                       /* 2 * (h / 2) */
    const int cy2 = h;                      /* 2 * the centre row (h / 2) */
    const int px2 = 2 * x + 1, py2 = 2 * y + 1;
    int cx2;
    if (px2 < r2) cx2 = r2;                                /* the left end's centre */
    else if (px2 > 2 * w - r2) cx2 = 2 * w - r2;           /* the right end's */
    else return true;                                      /* the straight middle */
    const int dx = px2 - cx2, dy = py2 - cy2;
    return dx * dx + dy * dy <= r2 * r2;
}

void orb_pill_blit_rows(const uint16_t *plane, int px, int py, int w, int h,
                        int y0, int rows, uint16_t *dst, int dst_w)
{
    if (!plane || !dst || w <= 0 || h <= 0 || rows <= 0 || dst_w <= 0) return;
    for (int r = 0; r < rows; r++) {
        const int y = y0 + r, ly = y - py;
        if (ly < 0 || ly >= h) continue;
        uint16_t *d = dst + (size_t)r * (size_t)dst_w;
        const uint16_t *s = plane + (size_t)ly * (size_t)w;
        for (int lx = 0; lx < w; lx++) {
            const int x = px + lx;
            if (x < 0 || x >= dst_w) continue;
            if (orb_pill_inside(lx, ly, w, h)) d[x] = s[lx];
        }
    }
}

/* The pill's box at (x1, y) .. (x1 + w - 1, y + h - 1): every corner inside the disc. */
static bool box_in_disc(int x1, int y, int w, int h, int disc)
{
    const int c2 = disc;                     /* twice the centre, pixel centres twice over */
    const long r2 = (long)disc * disc;       /* (2 * radius)^2 */
    const int xs[2] = { 2 * x1 + 1, 2 * (x1 + w - 1) + 1 };
    const int ys[2] = { 2 * y + 1, 2 * (y + h - 1) + 1 };
    for (int i = 0; i < 2; i++)
        for (int j = 0; j < 2; j++) {
            const long dx = xs[i] - c2, dy = ys[j] - c2;
            if (dx * dx + dy * dy > r2) return false;
        }
    return true;
}

int orb_pill_place_y(const orb_pill_band_t *bands, int n, int w, int h, int y_from, int disc,
                     int margin)
{
    if (w <= 0 || h <= 0 || disc <= 0 || w > disc || (n > 0 && !bands)) return -1;
    if (margin < 0) margin = 0;
    if (y_from < 0) y_from = 0;
    const int x1 = (disc - w) / 2, x2 = x1 + w - 1;
    for (int y = y_from; y + h <= disc; y++) {
        if (!box_in_disc(x1, y, w, h, disc)) continue;
        int clash = -1;
        for (int i = 0; i < n && clash < 0; i++) {
            const orb_pill_band_t *b = &bands[i];
            if (b->x2 < b->x1 || b->y2 < b->y1) continue;           /* an empty box */
            if (x2 + margin < b->x1 || x1 - margin > b->x2) continue;
            if (y + h - 1 + margin < b->y1 || y - margin > b->y2) continue;
            clash = i;
        }
        if (clash < 0) return y;
        y = bands[clash].y2 + margin;        /* past the band it meets (the loop adds 1) */
    }
    return -1;
}
