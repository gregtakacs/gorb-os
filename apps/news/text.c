/* text.c: folding and fitting a story's words. See text.h. */
#include "text.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "words.h"

int nt_utf8(uint32_t cp, char *u)
{
    if (!cp || (cp >= 0xD800 && cp <= 0xDFFF) || cp > 0x10FFFF) return 0;
    if (cp < 0x80) { u[0] = (char)cp; return 1; }
    if (cp < 0x800) { u[0] = (char)(0xC0 | cp >> 6); u[1] = (char)(0x80 | (cp & 0x3F)); return 2; }
    if (cp < 0x10000) {
        u[0] = (char)(0xE0 | cp >> 12); u[1] = (char)(0x80 | ((cp >> 6) & 0x3F));
        u[2] = (char)(0x80 | (cp & 0x3F));
        return 3;
    }
    u[0] = (char)(0xF0 | cp >> 18); u[1] = (char)(0x80 | ((cp >> 12) & 0x3F));
    u[2] = (char)(0x80 | ((cp >> 6) & 0x3F)); u[3] = (char)(0x80 | (cp & 0x3F));
    return 4;
}

/* One code point from s (advancing it), or 0xFFFFFFFF for a byte that starts nothing valid
 * (it is skipped alone). Overlong forms, surrogates and values past U+10FFFF are invalid. */
static uint32_t next_cp(const unsigned char **ps)
{
    const unsigned char *s = *ps;
    const unsigned c = s[0];
    int n;
    uint32_t cp, min;
    if (c < 0x80) { *ps = s + 1; return c; }
    if (c >= 0xC2 && c <= 0xDF) { n = 1; cp = c & 0x1F; min = 0x80; }
    else if (c >= 0xE0 && c <= 0xEF) { n = 2; cp = c & 0x0F; min = 0x800; }
    else if (c >= 0xF0 && c <= 0xF4) { n = 3; cp = c & 0x07; min = 0x10000; }
    else { *ps = s + 1; return 0xFFFFFFFFu; }
    for (int i = 1; i <= n; i++) {
        if ((s[i] & 0xC0) != 0x80) { *ps = s + 1; return 0xFFFFFFFFu; }
        cp = cp << 6 | (s[i] & 0x3F);
    }
    if (cp < min || cp > 0x10FFFF || (cp >= 0xD800 && cp <= 0xDFFF)) { *ps = s + 1; return 0xFFFFFFFFu; }
    *ps = s + 1 + n;
    return cp;
}

/* U+00A0..U+00FF, each its ASCII ("" drops it). */
static const char *const LATIN1[96] = {
    " ", "!", "c", "GBP", "", "JPY", "|", "S", "\"", "(c)", "a", "\"", "-", "", "(R)", "-",
    "deg", "+/-", "2", "3", "'", "u", "P", ".", ",", "1", "o", "\"", "1/4", "1/2", "3/4", "?",
    "A", "A", "A", "A", "A", "A", "AE", "C", "E", "E", "E", "E", "I", "I", "I", "I",
    "D", "N", "O", "O", "O", "O", "O", "x", "O", "U", "U", "U", "U", "Y", "Th", "ss",
    "a", "a", "a", "a", "a", "a", "ae", "c", "e", "e", "e", "e", "i", "i", "i", "i",
    "d", "n", "o", "o", "o", "o", "o", "/", "o", "u", "u", "u", "u", "y", "th", "y",
};
/* U+0100..U+017F, one letter each; '#' marks the four that spell two (IJ ij OE oe). */
static const char LATIN_A[] =
    "AaAaAaCcCcCcCcDdDdEeEeEeEeEeGgGgGgGgHhHhIiIiIiIiIi##JjKkkLlLlLlLlLlNnNnNnnNnOoOoOo##"
    "RrRrRrSsSsSsSsTtTtTtUuUuUuUuUuUuWwYyYZzZzZzs";

typedef struct { uint16_t cp; const char *s; } fold_t;
static const fold_t PUNCT[] = {
    {0x2010, "-"}, {0x2011, "-"}, {0x2012, "-"}, {0x2013, "-"}, {0x2014, "-"}, {0x2015, "-"},
    {0x2016, "|"}, {0x2017, "_"}, {0x2018, "'"}, {0x2019, "'"}, {0x201A, "'"}, {0x201B, "'"},
    {0x201C, "\""}, {0x201D, "\""}, {0x201E, "\""}, {0x201F, "\""}, {0x2020, "+"}, {0x2021, "+"},
    {0x2022, "*"}, {0x2023, ">"}, {0x2024, "."}, {0x2025, ".."}, {0x2026, "..."}, {0x2027, "-"},
    {0x2030, "%"}, {0x2032, "'"}, {0x2033, "\""}, {0x2039, "<"}, {0x203A, ">"}, {0x2044, "/"},
    {0x20AC, "EUR"}, {0x20B9, "Rs"}, {0x2122, "TM"}, {0x2190, "<-"}, {0x2192, "->"},
    {0x2212, "-"}, {0x2028, " "}, {0x2029, " "}, {0x2E3A, "-"}, {0x2E3B, "-"},
    {0x02BC, "'"}, {0x02C6, "^"}, {0x02DC, "~"}, {0x0192, "f"},
};

/* What cp folds to: a string, "" to drop it, or NULL for a letter with no ASCII ('?'). */
static const char *fold_cp(uint32_t cp, char one[2])
{
    if (cp == '\t' || cp == '\n' || cp == '\r') return " ";
    if (cp < 0x20 || cp == 0x7F || (cp >= 0x80 && cp < 0xA0)) return "";       /* controls */
    if (cp < 0x7F) { one[0] = (char)cp; one[1] = 0; return one; }
    if (cp <= 0xFF) return LATIN1[cp - 0xA0];
    if (cp <= 0x17F) {
        const char c = LATIN_A[cp - 0x100];
        if (c != '#') { one[0] = c; one[1] = 0; return one; }
        return cp == 0x132 ? "IJ" : cp == 0x133 ? "ij" : cp == 0x152 ? "OE" : "oe";
    }
    if ((cp >= 0x0300 && cp <= 0x036F) ||        /* combining marks: the letter stands */
        (cp >= 0x200B && cp <= 0x200F) ||         /* zero-width, LRM, RLM */
        (cp >= 0x202A && cp <= 0x202E) ||         /* bidi embeddings and overrides */
        (cp >= 0x2060 && cp <= 0x206F) ||         /* word joiner, bidi isolates, invisibles */
        (cp >= 0xFE00 && cp <= 0xFE0F) || cp == 0xFEFF || cp == 0x061C ||
        (cp >= 0xE0000 && cp <= 0xE007F) ||       /* tags */
        (cp >= 0x1F000 && cp <= 0x1FAFF) ||       /* emoji: no letter is lost */
        (cp >= 0x2600 && cp <= 0x27BF) || (cp >= 0xFFF0 && cp <= 0xFFFF))
        return "";
    if ((cp >= 0x2000 && cp <= 0x200A) || cp == 0x202F || cp == 0x205F || cp == 0x3000) return " ";
    for (size_t i = 0; i < sizeof PUNCT / sizeof PUNCT[0]; i++)
        if (PUNCT[i].cp == cp) return PUNCT[i].s;
    return NULL;
}

bool nt_fold(char *dst, size_t cap, const char *src)
{
    if (!cap) return src && *src;
    size_t n = 0;
    bool space = true;                            /* trims the front */
    const unsigned char *s = (const unsigned char *)(src ? src : "");
    while (*s) {
        const uint32_t cp = next_cp(&s);
        if (cp == 0xFFFFFFFFu) continue;
        char one[2];
        const char *f = fold_cp(cp, one);
        if (!f) f = "?";
        for (; *f; f++) {
            if (*f == ' ') { if (space) continue; space = true; }
            else space = false;
            if (n + 1 >= cap) { dst[n] = 0; while (n && dst[n - 1] == ' ') dst[--n] = 0; return true; }
            dst[n++] = *f;
        }
    }
    while (n && dst[n - 1] == ' ') n--;
    dst[n] = 0;
    return false;
}

void nt_fold_cut(char *dst, size_t cap, const char *src)
{
    if (!nt_fold(dst, cap, src) || cap < 8) return;
    size_t n = strlen(dst);
    if (n + 4 > cap) n = cap - 4;                 /* room for "..." */
    size_t k = n;
    while (k && dst[k] != ' ') k--;               /* back to a word's end */
    if (k && k >= n / 3) n = k;                  /* unless that loses two thirds */
    while (n && (dst[n - 1] == ' ' || dst[n - 1] == ',' || dst[n - 1] == '.')) n--;
    memcpy(dst + n, "...", 4);
}

static int adv(const nt_face_t *f, unsigned char c)
{
    return (c >= 0x20 && c <= 0x7E) ? f->adv[c - 0x20] : f->adv['?' - 0x20];
}

int nt_w(const nt_face_t *f, const char *s, size_t n)
{
    int w = 0;
    for (size_t i = 0; i < n && s[i]; i++) w += adv(f, (unsigned char)s[i]);
    return w;
}

int nt_wrap(const nt_face_t *f, const char *s, const int16_t *maxw, int lines, char *out, size_t cap)
{
    size_t o = 0;
    int used = 0;
    if (!cap) return 0;
    out[0] = 0;
    const char *p = s;
    const int dots = 3 * adv(f, '.');
    while (*p && used < lines) {
        while (*p == ' ') p++;
        if (!*p) break;
        const int W = maxw[used] > 0 ? maxw[used] : 0;
        /* the longest run that fits, ending at a word's end where there is one */
        size_t n = 0, brk = 0;
        int w = 0;
        while (p[n]) {
            const int a = adv(f, (unsigned char)p[n]);
            if (w + a > W) break;
            w += a;
            n++;
            if (!p[n] || p[n] == ' ') brk = n;
        }
        const bool all = !p[n];
        size_t take = all ? n : (brk ? brk : n);  /* a word wider than the line is broken */
        const bool last = used == lines - 1;
        const char *rest = p + take;
        while (*rest == ' ') rest++;
        bool cut = last && *rest;
        if (cut) {                                /* the story goes on: end on "..." */
            int tw = nt_w(f, p, take);            /* then taken back a byte at a time */
            while (take && tw + dots > W) tw -= adv(f, (unsigned char)p[--take]);
            size_t k = take;
            while (k && p[k] != ' ') k--;
            if (k > take / 2) take = k;           /* on a word's end, unless that loses half */
            while (take && (p[take - 1] == ' ' || p[take - 1] == ',')) take--;
        }
        if (!take && !cut) break;                 /* not even one byte fits */
        if (used && o + 1 < cap) out[o++] = '\n';
        for (size_t i = 0; i < take && o + 1 < cap; i++) out[o++] = p[i];
        if (cut) for (int i = 0; i < 3 && o + 1 < cap; i++) out[o++] = '.';
        out[o] = 0;
        used++;
        p += take;
        if (cut) break;
    }
    return used;
}

int nt_chord(int y, int r, int edge)
{
    const long dy = (long)y - r;
    const long room = (long)r * r - dy * dy;
    if (room <= 0) return 0;
    const int w = (int)(2.0 * sqrt((double)room)) - 2 * edge;
    return w > 0 ? w : 0;
}

void nt_age(char *out, size_t cap, int64_t now, int64_t when)
{
    if (!cap) return;
    out[0] = 0;
    if (now <= 0 || when <= 0) return;
    const int64_t d = now - when;
    if (d < -600) return;                         /* from the future: a clock we can't trust */
    if (d < 60) snprintf(out, cap, "%s", W_AGE_NOW);
    else if (d < 3600) snprintf(out, cap, W_AGE_MIN, (int)(d / 60));
    else if (d < 86400) snprintf(out, cap, W_AGE_HOUR, (int)(d / 3600));
    else snprintf(out, cap, W_AGE_DAY, (int)(d / 86400 > 999 ? 999 : d / 86400));
}
