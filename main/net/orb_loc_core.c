/* The LOC verb's operand — contract in orb_loc_core.h. Pure C: tools/host_loc_test.py builds it. */
#include "orb_loc_core.h"

#include <string.h>

/* -?\d{1,3}(\.\d{1,6})? over exactly n bytes, into millionths; within +-lim degrees. */
static int deg_e6(const char *s, size_t n, int32_t lim, int32_t *out)
{
    size_t i = 0, d = 0, f = 0;
    int neg = 0;
    int64_t whole = 0, frac = 0;
    if (n && s[0] == '-') { neg = 1; i = 1; }
    while (i < n && s[i] >= '0' && s[i] <= '9' && d < 4) { whole = whole * 10 + (s[i] - '0'); i++; d++; }
    if (d < 1 || d > 3) return 0;
    if (i < n) {
        if (s[i] != '.') return 0;
        i++;
        while (i < n && s[i] >= '0' && s[i] <= '9' && f < 7) { frac = frac * 10 + (s[i] - '0'); i++; f++; }
        if (f < 1 || f > 6 || i != n) return 0;
    }
    for (size_t k = f; k < 6; k++) frac *= 10;
    const int64_t v = whole * 1000000 + frac;
    if (v > (int64_t)lim * 1000000) return 0;
    *out = (int32_t)(neg ? -v : v);
    return 1;
}

static int nib(unsigned char c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

static int zone_char(unsigned char c)
{
    return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') ||
           c == '_' || c == '+' || c == '/' || c == '-';
}

const char *orb_loc_parse(const char *operand, int32_t *lat_e6, int32_t *lon_e6, char *zone,
                          size_t zcap)
{
    const char *f[3];
    size_t len[3];
    if (zone && zcap) zone[0] = '\0';
    if (!operand || !lat_e6 || !lon_e6 || !zone || zcap < ORB_LOC_ZONE_MAX + 1) return "bad-place";
    const char *p = operand;
    for (int k = 0; k < 3; k++) {
        f[k] = p;
        while (*p && *p != ' ') p++;
        len[k] = (size_t)(p - f[k]);
        if (!len[k]) return "bad-place";            /* a field missing, or two spaces */
        if (k < 2) {
            if (*p != ' ') return "bad-place";
            p++;
        }
    }
    if (*p) return "bad-place";                      /* a fourth field, or a trailing space */
    int32_t la = 0, lo = 0;
    if (!deg_e6(f[0], len[0], 90, &la) || !deg_e6(f[1], len[1], 180, &lo)) return "bad-place";
    if (len[2] == 1 && f[2][0] == '-') { *lat_e6 = la; *lon_e6 = lo; return NULL; }
    if (len[2] % 2 || len[2] / 2 > ORB_LOC_ZONE_MAX) return "bad-zone";
    char z[ORB_LOC_ZONE_MAX + 1];
    for (size_t i = 0; i < len[2] / 2; i++) {
        const int hi = nib((unsigned char)f[2][2 * i]), lw = nib((unsigned char)f[2][2 * i + 1]);
        if (hi < 0 || lw < 0) return "bad-zone";
        const unsigned char c = (unsigned char)((hi << 4) | lw);
        if (!zone_char(c)) return "bad-zone";
        z[i] = (char)c;
    }
    z[len[2] / 2] = '\0';
    memcpy(zone, z, len[2] / 2 + 1);
    *lat_e6 = la;
    *lon_e6 = lo;
    return NULL;
}

const char *orb_loc_why_word(const char *home_why)
{
    if (!home_why) return NULL;
    return strcmp(home_why, "home not ready") == 0 ? "not-ready" : "refused";
}
