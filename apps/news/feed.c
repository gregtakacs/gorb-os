/* feed.c: the news app's streaming RSS / Atom scanner. See feed.h. */
#include "feed.h"

#include <string.h>

#include "text.h"

enum { M_TEXT, M_ENT, M_LT, M_NAME, M_ATTR, M_BANG, M_COMMENT, M_CDATA, M_DECL, M_PI };
enum { NFF_NONE, NFF_TITLE, NFF_SUM, NFF_CONTENT, NFF_DATE, NFF_SKIP };

static bool is_name_start(unsigned char c)
{
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_' || c == ':' || c >= 0x80;
}

static bool is_space(unsigned char c) { return c == ' ' || c == '\t' || c == '\n' || c == '\r'; }

void nf_begin(nf_scan_t *s, nf_emit_fn emit, void *ctx)
{
    memset(s, 0, sizeof *s);
    s->emit = emit;
    s->ctx = ctx;
}

/* ---- the item's raw fields ------------------------------------------------------------ */

static void put(nf_scan_t *s, char c)
{
    if (!c) return;                               /* a NUL would end the story's string */
    switch (s->field) {
    case NFF_TITLE:   if (s->tlen < NF_RAW_TITLE - 1) s->rt[s->tlen++] = c; break;
    case NFF_SUM:
    case NFF_CONTENT: if (s->slen < NF_RAW_SUM - 1) s->rs[s->slen++] = c; break;
    case NFF_DATE:    if (s->dlen < NF_RAW_DATE - 1) s->rd[s->dlen++] = c; break;
    default: break;
    }
}

static void put_cp(nf_scan_t *s, uint32_t cp)
{
    char u[4];
    const int n = nt_utf8(cp, u);
    for (int i = 0; i < n; i++) put(s, u[i]);
}

static void finish_item(nf_scan_t *s)
{
    s->rt[s->tlen] = 0;
    s->rs[s->slen] = 0;
    s->rd[s->dlen] = 0;
    nf_clean_html(s->rt);
    nt_fold_cut(s->it.title, sizeof s->it.title, s->rt);
    if (!s->it.title[0]) return;                  /* a story with no headline is no story */
    nf_clean_html(s->rs);
    nt_fold_cut(s->it.sum, sizeof s->it.sum, s->rs);
    s->it.when = nf_date(s->rd);
    s->items++;
    if (s->emit && !s->emit(s->ctx, &s->it)) s->stopped = 1;
}

static int field_of(const char *n)
{
    if (!strcmp(n, "title")) return NFF_TITLE;
    if (!strcmp(n, "description") || !strcmp(n, "summary")) return NFF_SUM;
    if (!strcmp(n, "content") || !strcmp(n, "content:encoded")) return NFF_CONTENT;
    if (!strcmp(n, "pubDate") || !strcmp(n, "dc:date") || !strcmp(n, "published") ||
        !strcmp(n, "updated"))
        return NFF_DATE;
    return NFF_NONE;
}

static void start_el(nf_scan_t *s, const char *n, bool empty)
{
    if (!s->root) {
        s->root = (!strcmp(n, "rss") || !strcmp(n, "feed") || !strcmp(n, "rdf:RDF")) ? 1 : 2;
        if (s->root != 1) { s->stopped = 1; return; }
    }
    const int32_t d = s->depth + 1;               /* the depth this element stands at */
    if (!s->item_depth) {
        if (!empty && (!strcmp(n, "item") || !strcmp(n, "entry"))) {
            s->item_depth = d;
            s->tlen = s->slen = s->dlen = 0;
            s->have_sum = 0;
            s->field = NFF_NONE;
        }
    } else if (s->field == NFF_NONE && d == s->item_depth + 1 && !empty) {
        int f = field_of(n);
        if (f == NFF_TITLE && s->tlen) f = NFF_SKIP;                 /* the first title */
        if (f == NFF_DATE && s->dlen) f = NFF_SKIP;                  /* the first date */
        if (f == NFF_SUM) {
            if (s->have_sum) f = NFF_SKIP;
            else { s->have_sum = 1; s->slen = 0; }                   /* a summary beats content */
        } else if (f == NFF_CONTENT) {
            if (s->have_sum || s->slen) f = NFF_SKIP;
        }
        if (f != NFF_NONE) { s->field = (uint8_t)f; s->field_depth = d; }
    } else if (s->field != NFF_NONE) {
        put(s, ' ');                                                 /* words either side */
    }
    if (!empty) s->depth = d;
}

static void end_el(nf_scan_t *s)
{
    if (s->depth <= 0) return;                    /* an end with nothing open: ignored */
    if (s->field != NFF_NONE && s->depth == s->field_depth) s->field = NFF_NONE;
    else if (s->field != NFF_NONE) put(s, ' ');
    if (s->item_depth && s->depth == s->item_depth) {
        s->field = NFF_NONE;
        finish_item(s);
        s->item_depth = 0;
    }
    s->depth--;
}

static void tag_done(nf_scan_t *s)
{
    s->name[s->nlen < NF_NAME_MAX ? s->nlen : NF_NAME_MAX] = 0;
    if (s->nlen > NF_NAME_MAX) s->name[0] = 0;    /* too long to be one we read */
    if (s->is_end) end_el(s);
    else start_el(s, s->name, s->self_close);
    s->mode = M_TEXT;
}

/* ---- entities ------------------------------------------------------------------------ */

typedef struct { const char *n; uint16_t cp; } ent_t;
static const ent_t ENTS[] = {
    {"amp", '&'}, {"lt", '<'}, {"gt", '>'}, {"quot", '"'}, {"apos", '\''},
    {"nbsp", 0xA0}, {"rsquo", 0x2019}, {"lsquo", 0x2018}, {"rdquo", 0x201D}, {"ldquo", 0x201C},
    {"sbquo", 0x201A}, {"bdquo", 0x201E}, {"mdash", 0x2014}, {"ndash", 0x2013},
    {"hellip", 0x2026}, {"bull", 0x2022}, {"middot", 0xB7}, {"copy", 0xA9}, {"reg", 0xAE},
    {"trade", 0x2122}, {"deg", 0xB0}, {"pound", 0xA3}, {"euro", 0x20AC}, {"cent", 0xA2},
    {"yen", 0xA5}, {"laquo", 0xAB}, {"raquo", 0xBB}, {"times", 0xD7}, {"frac12", 0xBD},
    {"eacute", 0xE9}, {"egrave", 0xE8}, {"ecirc", 0xEA}, {"aacute", 0xE1}, {"agrave", 0xE0},
    {"acirc", 0xE2}, {"oacute", 0xF3}, {"ocirc", 0xF4}, {"iacute", 0xED}, {"uacute", 0xFA},
    {"ntilde", 0xF1}, {"ccedil", 0xE7}, {"auml", 0xE4}, {"ouml", 0xF6}, {"uuml", 0xFC},
    {"Eacute", 0xC9}, {"szlig", 0xDF}, {"shy", 0xAD}, {"zwj", 0x200D}, {"zwnj", 0x200C},
    {"lrm", 0x200E}, {"rlm", 0x200F}, {"thinsp", 0x2009}, {"ensp", 0x2002}, {"emsp", 0x2003},
};

/* An entity's name (without & and ;) to a code point: 0 when it is not one we know. Numeric
 * references are taken in full, but a code point a story cannot carry (NUL, a surrogate, past
 * U+10FFFF) is 0, so it is dropped, never written out as bytes. */
static uint32_t ent_cp(const char *n, size_t len)
{
    if (len >= 2 && n[0] == '#') {
        uint32_t v = 0;
        size_t i = 1;
        const bool hex = n[1] == 'x' || n[1] == 'X';
        if (hex) i = 2;
        if (i >= len) return 0;
        for (; i < len; i++) {
            const char c = n[i];
            uint32_t d;
            if (c >= '0' && c <= '9') d = (uint32_t)(c - '0');
            else if (hex && c >= 'a' && c <= 'f') d = (uint32_t)(c - 'a' + 10);
            else if (hex && c >= 'A' && c <= 'F') d = (uint32_t)(c - 'A' + 10);
            else return 0;
            v = v * (hex ? 16u : 10u) + d;
            if (v > 0x10FFFF) return 0;
        }
        if (!v || (v >= 0xD800 && v <= 0xDFFF)) return 0;
        return v;
    }
    for (size_t k = 0; k < sizeof ENTS / sizeof ENTS[0]; k++)
        if (strlen(ENTS[k].n) == len && !memcmp(ENTS[k].n, n, len)) return ENTS[k].cp;
    return 0;
}

static bool ent_char(char c)
{
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '#';
}

static void text_byte(nf_scan_t *s, unsigned char c);

static void ent_flush_literal(nf_scan_t *s)
{
    put(s, '&');
    for (uint16_t i = 0; i < s->klen; i++) put(s, s->scratch[i]);
}

/* ---- the lexer ----------------------------------------------------------------------- */

static void text_byte(nf_scan_t *s, unsigned char c)
{
    if (c == '<') { s->mode = M_LT; return; }
    if (c == '&') { s->mode = M_ENT; s->klen = 0; return; }
    put(s, (char)c);
}

static void step(nf_scan_t *s, unsigned char c)
{
    switch (s->mode) {
    case M_TEXT:
        text_byte(s, c);
        return;
    case M_ENT:
        if (c == ';') {
            const uint32_t cp = ent_cp(s->scratch, s->klen);
            if (cp) put_cp(s, cp);
            else if (s->klen && s->scratch[0] != '#') ent_flush_literal(s), put(s, ';');
            s->mode = M_TEXT;
        } else if (ent_char((char)c) && s->klen < sizeof s->scratch) {
            s->scratch[s->klen++] = (char)c;
        } else {                                  /* a bare '&': it stands as written */
            ent_flush_literal(s);
            s->mode = M_TEXT;
            text_byte(s, c);
        }
        return;
    case M_LT:
        s->self_close = s->is_end = 0;
        s->nlen = 0;
        if (c == '/') { s->is_end = 1; s->mode = M_NAME; }
        else if (c == '!') { s->mode = M_BANG; s->klen = 0; }
        else if (c == '?') { s->mode = M_PI; s->klen = 0; }
        else if (is_name_start(c)) { s->name[s->nlen++] = (char)c; s->mode = M_NAME; }
        else { put(s, '<'); s->mode = M_TEXT; text_byte(s, c); }   /* "a < b": text */
        return;
    case M_NAME:
        if (is_space(c) || c == '>' || c == '/') {
            if (c == '>') { tag_done(s); return; }
            if (c == '/') s->self_close = 1;
            s->mode = M_ATTR;
            s->qchar = 0;
            return;
        }
        if (s->nlen < NF_NAME_MAX) s->name[s->nlen] = (char)c;
        if (s->nlen <= NF_NAME_MAX) s->nlen++;
        return;
    case M_ATTR:
        if (s->qchar) { if (c == s->qchar) s->qchar = 0; return; }
        if (c == '"' || c == '\'') { s->qchar = c; s->self_close = 0; return; }
        if (c == '>') { tag_done(s); return; }
        if (c == '/') { s->self_close = 1; return; }
        if (!is_space(c)) s->self_close = 0;
        return;
    case M_BANG: {
        static const char CD[] = "[CDATA[";
        s->scratch[s->klen++] = (char)c;
        if (s->klen <= 2 && !memcmp(s->scratch, "--", s->klen)) {
            if (s->klen == 2) { s->mode = M_COMMENT; s->klen = 0; }
            return;
        }
        if (s->klen <= 7 && !memcmp(s->scratch, CD, s->klen)) {
            if (s->klen == 7) { s->mode = M_CDATA; s->klen = 0; }
            return;
        }
        s->mode = M_DECL;                         /* <!DOCTYPE ...>, <!ENTITY ...> */
        s->klen = 0;
        if (c == '[') s->klen = 1;
        else if (c == '>') s->mode = M_TEXT;
        return;
    }
    case M_COMMENT:
        if (c == '-') { if (s->klen < 2) s->klen++; }
        else if (c == '>' && s->klen >= 2) s->mode = M_TEXT;
        else s->klen = 0;
        return;
    case M_CDATA:
        if (c == ']') { if (s->klen == 2) put(s, ']'); else s->klen++; return; }
        if (c == '>' && s->klen == 2) { s->mode = M_TEXT; s->klen = 0; return; }
        while (s->klen) { put(s, ']'); s->klen--; }
        put(s, (char)c);
        return;
    case M_DECL:                                  /* klen counts the internal subset's [ ] */
        if (c == '[') { if (s->klen < 1000) s->klen++; }
        else if (c == ']') { if (s->klen) s->klen--; }
        else if (c == '>' && !s->klen) s->mode = M_TEXT;
        return;
    case M_PI:
        if (c == '?') s->klen = 1;
        else if (c == '>' && s->klen) s->mode = M_TEXT;
        else s->klen = 0;
        return;
    }
}

size_t nf_feed(nf_scan_t *s, const char *buf, size_t n)
{
    const uint32_t had = s->items;
    size_t i = 0;
    while (i < n && !s->stopped) {
        step(s, (unsigned char)buf[i++]);
        if (s->items != had) break;               /* a story finished: the caller's step ends */
    }
    return i;
}

int nf_end(nf_scan_t *s)
{
    if (s->root != 1) return NF_NOT_FEED;
    return s->items ? NF_OK : NF_EMPTY;
}

/* ---- a summary's HTML to its words ---------------------------------------------------- */

void nf_clean_html(char *s)
{
    /* tags out first: what an entity spells after that ("&lt;") is the story's text */
    char *w = s;
    for (const char *r = s; *r;) {
        if (r[0] == '<' && (is_name_start((unsigned char)r[1]) || r[1] == '/' || r[1] == '!' || r[1] == '?')) {
            const char *e = r + 1;               /* its end, past any quoted '>' */
            for (char q = 0; *e && (q || *e != '>'); e++)
                if (q) { if (*e == q) q = 0; }
                else if (*e == '"' || *e == '\'') q = *e;
            if (!*e) break;                       /* a cut tag: the rest is markup */
            *w++ = ' ';                           /* "</p><p>" keeps its words apart */
            r = e + 1;
            continue;
        }
        *w++ = *r++;
    }
    *w = 0;
    /* then entities, into UTF-8 in place (no reference is shorter than what it spells) */
    w = s;
    for (const char *r = s; *r;) {
        if (*r == '&') {
            const char *e = r + 1;
            while (*e && e - r <= 10 && ent_char(*e)) e++;
            if (*e == ';' && e > r + 1) {
                const uint32_t cp = ent_cp(r + 1, (size_t)(e - r - 1));
                if (cp) {
                    char u[4];
                    const int n = nt_utf8(cp, u);
                    if (n <= e - r + 1) { memcpy(w, u, (size_t)n); w += n; r = e + 1; continue; }
                } else if (r[1] == '#') { r = e + 1; continue; }     /* a bad reference: gone */
            }
        }
        *w++ = *r++;
    }
    *w = 0;
}

/* ---- dates --------------------------------------------------------------------------- */

static int64_t days_from_civil(int64_t y, int m, int d)
{
    y -= m <= 2;
    const int64_t era = (y >= 0 ? y : y - 399) / 400;
    const int64_t yoe = y - era * 400;
    const int64_t doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
    const int64_t doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    return era * 146097 + doe - 719468;
}

static int num(const char **p, int max_digits)
{
    int v = 0, n = 0;
    while (n < max_digits && **p >= '0' && **p <= '9') { v = v * 10 + (**p - '0'); (*p)++; n++; }
    return n ? v : -1;
}

static void skip_sp(const char **p) { while (**p == ' ' || **p == '\t' || **p == ',' || **p == '\n' || **p == '\r') (*p)++; }

static int month_of(const char *p)
{
    static const char M[] = "JanFebMarAprMayJunJulAugSepOctNovDec";
    for (int i = 0; i < 12; i++) {
        const char *m = M + 3 * i;
        if ((p[0] | 0x20) == (m[0] | 0x20) && (p[1] | 0x20) == m[1] && (p[2] | 0x20) == m[2]) return i + 1;
    }
    return 0;
}

/* The zone after a time: Z, GMT/UT/UTC, the US letters RFC 822 names, +hhmm or +hh:mm.
 * Answers minutes east of UTC, and false for nothing we read (taken as UTC). */
static int zone_min(const char *p)
{
    skip_sp(&p);
    if (*p == '+' || *p == '-') {
        const int sign = *p == '-' ? -1 : 1;
        p++;
        const int h = num(&p, 2);
        if (*p == ':') p++;
        const int m = num(&p, 2);
        if (h < 0 || h > 14) return 0;
        return sign * (h * 60 + (m > 0 && m < 60 ? m : 0));
    }
    static const struct { const char *z; int h; } Z[] = {
        {"EST", -5}, {"EDT", -4}, {"CST", -6}, {"CDT", -5}, {"MST", -7}, {"MDT", -6},
        {"PST", -8}, {"PDT", -7}, {"AEST", 10}, {"AEDT", 11}, {"BST", 1}, {"CET", 1}, {"CEST", 2},
    };
    for (size_t i = 0; i < sizeof Z / sizeof Z[0]; i++)
        if (!strncmp(p, Z[i].z, strlen(Z[i].z))) return Z[i].h * 60;
    return 0;
}

int64_t nf_date(const char *s)
{
    const char *p = s;
    skip_sp(&p);
    int y, mo, d, hh = 0, mi = 0, ss = 0;
    const char *q = p;
    y = num(&q, 4);
    if (y >= 1970 && *q == '-') {                 /* ISO 8601 */
        q++;
        mo = num(&q, 2);
        if (*q++ != '-') return 0;
        d = num(&q, 2);
        if (*q == 'T' || *q == 't' || *q == ' ') {
            q++;
            hh = num(&q, 2);
            if (*q == ':') { q++; mi = num(&q, 2); }
            if (*q == ':') { q++; ss = num(&q, 2); }
            if (*q == '.' || *q == ',') { q++; while (*q >= '0' && *q <= '9') q++; }
        }
        p = q;
    } else {                                      /* RFC 822: [Day,] d Mon yyyy hh:mm[:ss] zone */
        if (!(*p >= '0' && *p <= '9')) { while (*p && *p != ' ' && *p != ',') p++; skip_sp(&p); }
        d = num(&p, 2);
        skip_sp(&p);
        mo = month_of(p);
        if (!mo) return 0;
        while (*p && *p != ' ') p++;
        skip_sp(&p);
        y = num(&p, 4);
        if (y >= 0 && y < 100) y += y < 70 ? 2000 : 1900;
        skip_sp(&p);
        hh = num(&p, 2);
        if (*p == ':') { p++; mi = num(&p, 2); }
        if (*p == ':') { p++; ss = num(&p, 2); }
    }
    if (y < 1970 || y > 2200 || mo < 1 || mo > 12 || d < 1 || d > 31 || hh < 0 || hh > 23 ||
        mi < 0 || mi > 59 || ss < 0 || ss > 60)
        return 0;
    const int64_t t = days_from_civil(y, mo, d) * 86400 + hh * 3600 + mi * 60 + ss;
    return t - (int64_t)zone_min(p) * 60;
}
