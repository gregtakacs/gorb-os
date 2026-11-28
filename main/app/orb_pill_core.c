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
