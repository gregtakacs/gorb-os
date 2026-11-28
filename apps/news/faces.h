/* faces.h: the system faces' widths, for fitting words drawn with orb_cv_text (no theme).
 *
 * px per byte 0x20..0x7E, rounded up: glyph_dsc[1..95]'s adv_w / 16 in LVGL's
 * lv_font_montserrat_{14,18,28}.c, the faces the SDK's ORB_FONT_14/18/28 draw with (the same
 * numbers apps/flights/main.c carries for 14 and 18). Kerning only pulls a pair closer, so a
 * sum of ceilings is never under what the face draws. tools/host_news_test.py holds these to
 * the LVGL sources when the machine has them. Line heights are the fonts' own line_height. */
#pragma once
#include <stdint.h>

static const uint8_t NF_ADV_14[95] = {
    4, 4, 6, 10, 9, 12, 10, 3, 5, 5, 6, 9, 4, 6, 4, 5, 10, 6, 9, 8, 10, 9, 9, 9, 9, 9, 4, 4,
    9, 9, 9, 8, 15, 11, 11, 11, 12, 10, 9, 11, 12, 5, 8, 11, 9, 14, 12, 12, 11, 12, 11, 9, 9,
    12, 10, 16, 10, 10, 10, 5, 5, 5, 9, 7, 9, 9, 10, 8, 10, 9, 5, 10, 10, 4, 4, 9, 4, 15, 10,
    9, 10, 10, 6, 7, 6, 10, 8, 13, 8, 8, 8, 5, 5, 5, 9 };
static const uint8_t NF_ADV_18[95] = {
    5, 5, 8, 13, 12, 16, 13, 4, 7, 7, 8, 11, 5, 7, 5, 7, 12, 7, 11, 11, 13, 11, 12, 11, 12,
    12, 5, 5, 11, 11, 11, 11, 19, 14, 14, 13, 15, 13, 12, 14, 15, 6, 10, 13, 11, 18, 15, 16,
    13, 16, 14, 12, 11, 15, 13, 21, 13, 12, 12, 6, 7, 6, 11, 9, 11, 11, 13, 11, 13, 11, 7,
    13, 13, 5, 6, 12, 5, 19, 13, 12, 13, 13, 8, 9, 8, 13, 11, 17, 10, 11, 10, 7, 6, 7, 11 };
static const uint8_t NF_ADV_28[95] = {
    8, 8, 11, 20, 18, 24, 20, 6, 10, 10, 12, 17, 7, 11, 7, 10, 19, 11, 17, 16, 19, 17, 18, 17,
    19, 18, 7, 7, 17, 17, 17, 17, 29, 21, 22, 21, 24, 19, 18, 22, 23, 9, 15, 21, 17, 27, 23, 24,
    21, 24, 21, 18, 17, 23, 20, 32, 19, 19, 19, 10, 10, 10, 17, 14, 17, 17, 20, 16, 20, 18, 10,
    20, 20, 8, 8, 18, 8, 30, 20, 18, 20, 20, 12, 14, 12, 19, 16, 26, 16, 16, 15, 10, 9, 10, 17 };
#define NF_LH_14 16
#define NF_LH_18 21
#define NF_LH_28 30
