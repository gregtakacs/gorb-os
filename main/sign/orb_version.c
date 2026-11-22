/* orb_version.c — the one version order, a port of the hub's version.go (ruling 56).
 *
 * Same precedence rules as tools/orb-manager/internal/firmware/version.go
 * (Compare / comparePre): numbers compare numerically, a pre-release ranks below
 * the release it precedes, numeric identifiers below alphanumeric ones, a shorter
 * identifier set below a longer one that starts with it, and build metadata never
 * orders — v1.2.3+a and v1.2.3+b are one release built differently, which is the
 * knob case, not the newer case. The grammar is docs/signing.md §5's (which the
 * hub accepts for anything it orders after K1); parse rules live in the header.
 *
 * Pure C99, no allocation, no I/O: host-tested as shipped by
 * tools/host_sig_test.py and compiled into the firmware unchanged.
 */
#include <string.h>

#include "orb_version.h"

#define VER_MAX 31 /* the whole stamp, bytes, NUL excluded */

typedef struct {
    int num[3];
    const char *pre;      /* pre-release span, NULL when absent */
    size_t pre_len;
} vstamp_t;

static int is_digit(unsigned char c) { return c >= '0' && c <= '9'; }

static int is_alnumish(unsigned char c)
{
    return is_digit(c) || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '-';
}

/* MAJOR/MINOR/PATCH: `0` or 1-5 digits with no leading zero. */
static int parse_num(const char *s, size_t n, int *out)
{
    int v = 0;
    size_t i;
    if (n == 0 || n > 5 || !is_digit((unsigned char) s[0])) {
        return -1;
    }
    if (n > 1 && s[0] == '0') {
        return -1;
    }
    for (i = 0; i < n; i++) {
        if (!is_digit((unsigned char) s[i])) {
            return -1;
        }
        v = v * 10 + (s[i] - '0');
    }
    *out = v;
    return 0;
}

/* Dot-separated identifiers; every one non-empty, and either a number without a
 * leading zero or an alphanumeric [0-9A-Za-z-]+ run (which may start with a
 * digit or a dash — semver's rule, the same one version.go's validPre enforces). */
static int parse_ids(const char *s, size_t n, int numeric_strict)
{
    size_t i = 0;
    if (n == 0) {
        return -1;
    }
    for (;;) {
        size_t start = i;
        int all_digits = 1;
        while (i < n && s[i] != '.') {
            if (!is_alnumish((unsigned char) s[i])) {
                return -1;
            }
            if (!is_digit((unsigned char) s[i])) {
                all_digits = 0;
            }
            i++;
        }
        if (i == start) {
            return -1; /* empty identifier */
        }
        if (numeric_strict && all_digits && (i - start) > 1 && s[start] == '0') {
            return -1; /* numeric identifier with a leading zero */
        }
        if (i == n) {
            return 0;
        }
        i++; /* the dot; another identifier must follow */
    }
}

static int parse_stamp(const char *s, vstamp_t *v)
{
    size_t len, pos;
    int i;
    if (s == NULL) {
        return -1;
    }
    len = strlen(s);
    if (len == 0 || len > VER_MAX || s[0] != 'v') {
        return -1;
    }
    pos = 1;
    for (i = 0; i < 3; i++) {
        size_t start = pos;
        while (pos < len && is_digit((unsigned char) s[pos])) {
            pos++;
        }
        if (parse_num(s + start, pos - start, &v->num[i]) != 0) {
            return -1;
        }
        if (i < 2) {
            if (pos == len || s[pos] != '.') {
                return -1;
            }
            pos++;
        }
    }
    v->pre = NULL;
    v->pre_len = 0;
    if (pos == len) {
        return 0;
    }
    if (s[pos] == '-') {
        size_t pre_start = ++pos;
        while (pos < len && s[pos] != '+') {
            pos++;
        }
        v->pre = s + pre_start;
        v->pre_len = pos - pre_start;
        if (parse_ids(v->pre, v->pre_len, 1) != 0) {
            return -1;
        }
    }
    if (pos == len) {
        return 0;
    }
    if (s[pos] != '+') {
        return -1;
    }
    pos++;
    {
        size_t build_start = pos;
        while (pos < len && s[pos] != '.') {
            if (!is_alnumish((unsigned char) s[pos])) {
                return -1;
            }
            pos++;
        }
        if (pos == build_start) {
            return -1;
        }
        if (pos < len && s[pos] == '.') {
            if (parse_ids(s + build_start, len - build_start, 0) != 0) {
                return -1;
            }
            pos = len;
        }
    }
    return pos == len ? 0 : -1;
}

static int ident_numeric(const char *s, size_t n)
{
    size_t i;
    for (i = 0; i < n; i++) {
        if (!is_digit((unsigned char) s[i])) {
            return 0;
        }
    }
    return n > 0;
}

static int signdiff(long a, long b) { return a < b ? -1 : (a > b ? 1 : 0); }

/* semver's identifier order: numeric by value, numeric below alphanumeric,
 * alphanumeric lexically, and never by length alone inside a pair. */
static int cmp_ident(const char *a, size_t an, const char *b, size_t bn)
{
    int an_n = ident_numeric(a, an), bn_n = ident_numeric(b, bn);
    if (an_n && bn_n) {
        return an != bn ? signdiff((long) an, (long) bn)
                        : memcmp(a, b, an); /* equal width digits, digit by digit */
    }
    if (an_n) {
        return -1;
    }
    if (bn_n) {
        return 1;
    }
    {
        size_t m = an < bn ? an : bn;
        int c = memcmp(a, b, m);
        return c != 0 ? signdiff(c, 0) : signdiff((long) an, (long) bn);
    }
}

static size_t next_ident(const char *s, size_t n, size_t *off)
{
    size_t start = *off, i = start;
    while (i < n && s[i] != '.') {
        i++;
    }
    *off = i + 1;
    return i - start;
}

/* version.go's comparePre, to the decision. */
static int cmp_pre(const vstamp_t *a, const vstamp_t *b)
{
    size_t ao = 0, bo = 0;
    if (a->pre == b->pre) {
        return 0;
    }
    if (a->pre == NULL) {
        return 1; /* a final release outranks any candidate of it */
    }
    if (b->pre == NULL) {
        return -1;
    }
    if (a->pre_len == b->pre_len && memcmp(a->pre, b->pre, a->pre_len) == 0) {
        return 0;
    }
    for (;;) {
        size_t a_start = ao, b_start = bo;
        size_t an = next_ident(a->pre, a->pre_len, &ao);
        size_t bn = next_ident(b->pre, b->pre_len, &bo);
        int c;
        if (a_start >= a->pre_len || b_start >= b->pre_len) {
            break;
        }
        c = cmp_ident(a->pre + a_start, an, b->pre + b_start, bn);
        if (c != 0) {
            return c;
        }
        if (ao > a->pre_len || bo > b->pre_len) {
            break;
        }
    }
    {
        int ac = 0, bc = 0;
        size_t t;
        for (t = 0; t <= a->pre_len; t++) {
            if (t == a->pre_len || a->pre[t] == '.') {
                ac++;
            }
        }
        for (t = 0; t <= b->pre_len; t++) {
            if (t == b->pre_len || b->pre[t] == '.') {
                bc++;
            }
        }
        return signdiff(ac, bc);
    }
}

static int cmp_stamps(const vstamp_t *a, const vstamp_t *b)
{
    int i;
    for (i = 0; i < 3; i++) {
        if (a->num[i] != b->num[i]) {
            return signdiff(a->num[i], b->num[i]);
        }
    }
    return cmp_pre(a, b);
}

int orb_version_cmp(const char *a, const char *b, int *cmp)
{
    vstamp_t va, vb;
    if (parse_stamp(a, &va) != 0 || parse_stamp(b, &vb) != 0) {
        return -1;
    }
    *cmp = cmp_stamps(&va, &vb);
    return 0;
}

orb_ver_order_t orb_version_order(const char *installed, const char *incoming)
{
    int cmp = 0;
    if (installed == NULL || incoming == NULL) {
        return ORB_VER_ASK;
    }
    if (*installed && strcmp(installed, incoming) == 0) {
        return ORB_VER_IDENTICAL;
    }
    if (orb_version_cmp(installed, incoming, &cmp) == 0 && cmp < 0) {
        return ORB_VER_NEWER;
    }
    return ORB_VER_ASK;
}
