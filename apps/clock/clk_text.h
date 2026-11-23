/* clk_text.h — the clock's words (docs/specs/clock-text-design.md §4-5), pure C: no imports,
 * no libc beyond <stdint.h>, so tools/host_clock_text_test.py compiles it on a host and
 * checks it against the editor's own formatter (watch-engine.js dtRun, by the vectors in
 * tools/data/clock_text_vectors.json).
 *
 * The theme's values blob (layout CLK_TEXT_VER) is the clock's text table:
 *
 *   u8 n                          entries
 *   per entry: u8 tag, u8 kind    the row (its slot) and what it is
 *     kind 1, a fixed set's cell: u8 src, u8 digit, u8 vmin
 *                                 the row's frames are its values; the clock shows frame
 *                                 digit_of(src, digit, value) - vmin when the value changes
 *     kind 2, a glyph label:      u8 case (0 upper, 1 as written, 2 lower), u8 len, len bytes
 *                                 of program; the clock writes the string when it changes
 *
 * A program is literal bytes 0x20..0x7E (already cased by the editor) and token bytes:
 * 0x80 | op, or 0xC0 | op to strip leading zeros and spaces (strftime's %-x). The ops are
 * watch-engine.js dtToken's, one for one. */
#pragma once

#include <stdint.h>

#define CLK_TEXT_VER   1
#define CLK_TEXT_MAX   24
#define CLK_TEXT_PICK  1
#define CLK_TEXT_LABEL 2
#define CLK_TEXT_OUT   64      /* a written line, NUL included */

typedef struct {
    uint8_t tag, kind;
    uint8_t src, digit, vmin;   /* kind 1 */
    uint8_t cs, len;            /* kind 2 */
    const uint8_t *prog;
} clk_text_t;

typedef struct { int sec, min, hour, mday, mon, year, wday, yday; } clk_tm_t;   /* year: full */

/* The table's entries into out[]; their count, or -1 for a table this reader cannot walk
 * (a torn entry, an unknown kind). Nothing is copied: the entries point into b. */
static int clk_text_parse(const uint8_t *b, uint32_t n, clk_text_t *out, int max)
{
    if (!n) return 0;
    uint32_t at = 1;
    const int cnt = b[0];
    if (cnt > max) return -1;
    for (int i = 0; i < cnt; i++) {
        if (at + 2 > n) return -1;
        clk_text_t *e = &out[i];
        e->tag = b[at]; e->kind = b[at + 1]; at += 2;
        e->src = e->digit = e->vmin = e->cs = e->len = 0; e->prog = 0;
        if (e->kind == CLK_TEXT_PICK) {
            if (at + 3 > n) return -1;
            e->src = b[at]; e->digit = b[at + 1]; e->vmin = b[at + 2]; at += 3;
        } else if (e->kind == CLK_TEXT_LABEL) {
            if (at + 2 > n) return -1;
            e->cs = b[at]; e->len = b[at + 1]; at += 2;
            if (at + e->len > n) return -1;
            e->prog = b + at; at += e->len;
        } else return -1;
    }
    return cnt;
}

static const char *const CLK_DAYS[7] = { "Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday" };
static const char *const CLK_MONTHS[12] = { "January", "February", "March", "April", "May", "June", "July",
                                            "August", "September", "October", "November", "December" };

/* days since 1970-01-01 of a civil date (Howard Hinnant's days_from_civil) */
static int32_t clk_days(int y, int m, int d)
{
    y -= m <= 2;
    const int32_t era = (y >= 0 ? y : y - 399) / 400;
    const uint32_t yoe = (uint32_t)(y - era * 400);
    const uint32_t doy = (uint32_t)((153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1);
    const uint32_t doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    return era * 146097 + (int32_t)doe - 719468;
}
static int clk_wday_of(int32_t days) { int w = (int)((days + 4) % 7); return w < 0 ? w + 7 : w; }
static void clk_civil(int32_t z, int *y, int *m, int *d)
{
    z += 719468;
    const int32_t era = (z >= 0 ? z : z - 146096) / 146097;
    const uint32_t doe = (uint32_t)(z - era * 146097);
    const uint32_t yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    const uint32_t doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    const uint32_t mp = (5 * doy + 2) / 153;
    *d = (int)(doy - (153 * mp + 2) / 5 + 1);
    *m = (int)(mp < 10 ? mp + 3 : mp - 9);
    *y = (int)yoe + era * 400 + (*m <= 2);
}
/* the ISO week, as watch-engine.js dtIso counts it: the week's Thursday against its year's 4 January */
static int clk_iso_week(const clk_tm_t *t)
{
    const int32_t day = clk_days(t->year, t->mon + 1, t->mday);
    const int32_t thu = day - (t->wday + 6) % 7 + 3;
    int ty, tm, td;
    clk_civil(thu, &ty, &tm, &td);
    const int32_t y0 = clk_days(ty, 1, 4);
    const int k = (int)(thu - y0) - 3 + (clk_wday_of(y0) + 6) % 7;     /* a multiple of 7 */
    return 1 + (k >= 0 ? (k + 3) / 7 : -((-k + 3) / 7));
}

static int clk_put(char *o, int at, int cap, char c) { if (at < cap - 1) o[at] = c; return at + 1; }
static char clk_cased(char c, int cs)
{
    if (cs == 0 && c >= 'a' && c <= 'z') return (char)(c - 32);
    if (cs == 2 && c >= 'A' && c <= 'Z') return (char)(c + 32);
    return c;
}
/* one token's text into t[] (NUL-terminated), as dtToken writes it */
static void clk_token(int op, const clk_tm_t *tm, int cs, char *t)
{
    int n = 0, v = -1, w = 0;
    const char *s = 0;
    int lim = -1;
    char pad = '0';
    const int doy = tm->yday + 1;
    switch (op) {
    case 0x00: v = tm->year; w = 1; break;
    case 0x01: v = tm->year % 100; w = 2; break;
    case 0x02: s = CLK_MONTHS[tm->mon]; break;
    case 0x03: s = CLK_MONTHS[tm->mon]; lim = 3; break;
    case 0x04: v = tm->mon + 1; w = 2; break;
    case 0x05: v = tm->mon + 1; w = 1; break;
    case 0x06: v = doy; w = 3; break;
    case 0x07: v = doy; w = 1; break;
    case 0x08: {
        v = tm->mday; w = 1;
        const int r = v % 100;
        s = (r >= 11 && r <= 13) ? "th" : (v % 10 == 1) ? "st" : (v % 10 == 2) ? "nd" : (v % 10 == 3) ? "rd" : "th";
        break; }
    case 0x09: v = tm->mday; w = 2; break;
    case 0x0A: v = tm->mday; w = 1; break;
    case 0x0B: s = CLK_DAYS[tm->wday]; break;
    case 0x0C: s = CLK_DAYS[tm->wday]; lim = 3; break;
    case 0x0D: s = CLK_DAYS[tm->wday]; lim = 2; break;
    case 0x0E: v = tm->wday; w = 1; break;
    case 0x0F: v = tm->wday ? tm->wday : 7; w = 1; break;
    case 0x10: v = clk_iso_week(tm); w = 2; break;
    case 0x11: v = clk_iso_week(tm); w = 1; break;
    case 0x12: v = tm->mon / 3 + 1; w = 1; break;
    case 0x13: v = tm->mday; w = 2; pad = ' '; break;
    case 0x14: v = (doy + 6 - tm->wday) / 7; w = 2; break;
    case 0x15: v = tm->hour; w = 2; break;
    case 0x16: v = tm->hour % 12 ? tm->hour % 12 : 12; w = 2; break;
    case 0x17: v = tm->min; w = 2; break;
    case 0x18: v = tm->sec; w = 2; break;
    case 0x19: s = tm->hour < 12 ? "AM" : "PM"; break;
    default: break;
    }
    if (v >= 0) {
        char d[12];
        int k = 0, x = v;
        do { d[k++] = (char)('0' + x % 10); x /= 10; } while (x && k < 11);
        while (k < w) d[k++] = pad;
        while (k) t[n++] = d[--k];
    }
    if (s) for (int i = 0; s[i] && (lim < 0 || i < lim); i++) t[n++] = clk_cased(s[i], cs);
    t[n] = 0;
}
/* the program written at tm into o[cap]; the line's length (clipped to cap - 1) */
static int clk_text_format(const uint8_t *prog, int len, int cs, const clk_tm_t *tm, char *o, int cap)
{
    int at = 0;
    for (int i = 0; i < len; i++) {
        const uint8_t b = prog[i];
        if (b < 0x80) { at = clk_put(o, at, cap, (char)b); continue; }
        char t[24];
        clk_token(b & 0x3F, tm, cs, t);
        int k = 0;
        if (b & 0x40) while ((t[k] == '0' || t[k] == ' ') && t[k + 1]) k++;
        for (; t[k]; k++) at = clk_put(o, at, cap, t[k]);
    }
    if (cap > 0) o[at < cap ? at : cap - 1] = 0;
    return at < cap ? at : cap - 1;
}
