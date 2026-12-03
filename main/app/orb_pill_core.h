/* orb_pill_core.h — the Studio Mode pill laid into a whole frame (v1.9.8, owner 2026-11-28).
 *
 * The pill lives on LVGL's top layer, so every LVGL screen shows it (the menu, Settings, set-up).
 * The carousel and the theme strip do not draw through LVGL: they hold the glass and push whole
 * frames they compose themselves, and the pill vanished under them — on the carousel's Settings
 * card above all, which has no app behind it to fade into. orb_link_badge keeps a copy of the
 * pill as a small wire-order plane; each of those composers hands its rows here last, and the
 * pill is laid over them inside its capsule (a rounded end of radius h/2), so it stands on every
 * screen. Pure C, no IDF include: tools/host_pill_overlay_test.py drives it. */
#ifndef ORB_PILL_CORE_H
#define ORB_PILL_CORE_H

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Inside the w x h capsule at its own (0,0): the straight middle, or within h/2 of an end's
 * centre. Pixel centres, so a 1 px sliver at a corner reads as outside. */
bool orb_pill_inside(int x, int y, int w, int h);

/* Lay a w x h plane (wire order, row-major, stride w) whose top-left is (px, py) on the glass
 * into dst, rows y0..y0+rows-1 of a dst_w wide frame (stride dst_w): only the plane's own
 * pixels inside the capsule are written, clipped to the frame. Nothing for a NULL plane or dst
 * or a non-positive size. */
void orb_pill_blit_rows(const uint16_t *plane, int px, int py, int w, int h,
                        int y0, int rows, uint16_t *dst, int dst_w);

/* v1.9.16e (greg, bench 16e): "the studio pill on every text/menu page should move further down
 * so the text is not covered by it. On app pages when it's just running in the background it's
 * in the right spot." On a text screen the badge hands its words' boxes here (labels with words,
 * code images, filled rows: the "bands", glass coordinates, inclusive) and the pill stands at the
 * first y at or below y_from where its w x h box, centred on the glass, keeps `margin` px clear
 * of every band and stays inside the disc (diameter `disc`, all four corners). -1 when no such y
 * exists down to the foot of the glass (the badge then keeps the pill off that screen rather than
 * cover words). Pure: tools/host_pill_overlay_test.py drives it with every text screen's bands. */
typedef struct { int16_t x1, y1, x2, y2; } orb_pill_band_t;
int orb_pill_place_y(const orb_pill_band_t *bands, int n, int w, int h, int y_from, int disc,
                     int margin);

#ifdef __cplusplus
}
#endif

#endif /* ORB_PILL_CORE_H */
