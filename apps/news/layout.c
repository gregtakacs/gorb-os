/* layout.c: where the news app's words stand. See layout.h. */
#include "layout.h"

#include <stdbool.h>
#include <stdio.h>
#include <string.h>

#include "words.h"

/* 3 on the glass: three lines a headline; 5: two; 10: one, in the small face. */
const nl_ladder_t NL_LADDER[3] = { {3, 3, 0}, {5, 2, 0}, {10, 1, 1} };

/* The width a line of height lh standing at y may take: the chord at its narrowest row. */
static int16_t line_w(int y, int lh)
{
    int row = y;
    if (y + lh <= NL_R) row = y;                  /* above the middle: its top is narrowest */
    else if (y >= NL_R) row = y + lh;             /* below: its foot */
    else row = NL_R;
    int w = nt_chord(row, NL_R, NL_EDGE);
    if (w > NL_MAXW) w = NL_MAXW;
    return (int16_t)w;
}

int nl_block_maxw(int id)
{
    if (id >= NL_META0 && id < NL_META0 + NL_SHOWN_MAX) return NL_SHORT_W;
    if (id == NL_FOOT || id == NL_CMETA) return NL_SHORT_W;
    if (id == NL_TITLE) return NL_TITLE_W;
    if (id == NL_CCOUNT) return NL_COUNT_W;
    return NL_MAXW;
}

static void widths(int16_t *mw, int n, int y, int lh, int cap)
{
    for (int i = 0; i < n; i++) {
        mw[i] = line_w(y + i * lh, lh);
        if (mw[i] > cap) mw[i] = (int16_t)cap;
    }
}

static void clear(nl_screen_t *s)
{
    for (int i = 0; i < NL_N; i++) { s->b[i].lines = 0; s->b[i].text[0] = 0; }
    s->body[0] = 0;
    s->mark_y = -1;
}

/* A block of at most `lines` lines of `src` at y; answers the lines it took. */
static int put(nl_screen_t *s, const nl_faces_t *fc, int id, int y, int face, int tone,
               int lines, const char *src)
{
    nl_block_t *b = &s->b[id];
    const nt_face_t *f = &fc->f[face];
    int16_t mw[16];
    if (lines > 16) lines = 16;
    if (lines < 1 || !src || !src[0]) { b->lines = 0; return 0; }
    widths(mw, lines, y, f->lh, nl_block_maxw(id));
    char *out = id == NL_CBODY ? s->body : b->text;
    const size_t cap = id == NL_CBODY ? sizeof s->body : sizeof b->text;
    const int n = nt_wrap(f, src, mw, lines, out, cap);
    b->y = (int16_t)y;
    b->lines = (uint8_t)n;
    b->face = (uint8_t)face;
    b->tone = (uint8_t)tone;
    return n;
}

void nl_meta(char *out, uint32_t cap, const ne_t *e, int i, int64_t now)
{
    char age[24];
    const ne_story_t *st = NE_STORY(e, i);
    nt_age(age, sizeof age, now, st->when);
    if (age[0]) snprintf(out, cap, W_META, ne_source(st->cat), age);
    else snprintf(out, cap, "%s", ne_source(st->cat));
}

int nl_top(int sel, int top, int n, int ladder)
{
    const int per = NL_LADDER[ladder < 0 || ladder > 2 ? 0 : ladder].per;
    if (sel < top) top = sel;
    if (sel >= top + per) top = sel - per + 1;
    const int last = n - per > 0 ? n - per : 0;
    if (top > last) top = last;
    if (top < 0) top = 0;
    return top;
}

/* The source lines of the stories on the glass, made once a screen (snprintf is not cheap in
 * an interpreted guest) and used by both of nl_list's passes. */
static char s_meta[NL_SHOWN_MAX][64];

/* The stories from y down; answers where the last one ends. */
static int stories(nl_screen_t *s, const nl_faces_t *fc, const ne_t *e, int sel, int top,
                   const nl_ladder_t *L, int y)
{
    const int hf = L->small ? NL_F_HEAD_S : NL_F_HEAD;
    const int hl = fc->f[hf].lh, ml = fc->f[NL_F_META].lh;
    s->mark_y = -1;
    for (int k = 0; k < NL_SHOWN_MAX; k++) s->b[NL_HEAD0 + k].lines = s->b[NL_META0 + k].lines = 0;
    for (int k = 0; k < L->per && k < NL_SHOWN_MAX; k++) {
        const int i = top + k;
        if (i < 0 || i >= e->nstories) break;
        if (k) y += L->small ? 0 : 4;
        /* a face taller than the ladder was made for: the story that would not fit stays off */
        if (y + (L->lines * hl + ml) > NL_LIST_BOTTOM && k) break;
        const int tone = i == sel ? NL_T_ACCENT : NL_T_NORMAL;
        const int got = put(s, fc, NL_HEAD0 + k, y, hf, tone, L->lines, NE_STORY(e, i)->title);
        if (i == sel) s->mark_y = (int16_t)y;
        y += got * hl;
        y += put(s, fc, NL_META0 + k, y, NL_F_META, i == sel ? NL_T_ACCENT : NL_T_QUIET, 1, s_meta[k]) * ml;
    }
    return y;
}

void nl_list(nl_screen_t *s, const nl_faces_t *fc, const ne_t *e, int sel, int top, int ladder,
             int64_t now, const char *foot, int foot_tone)
{
    clear(s);
    if (ladder < 0 || ladder > 2) ladder = 0;
    const nl_ladder_t *L = &NL_LADDER[ladder];
    put(s, fc, NL_TITLE, NL_TITLE_Y, NL_F_TITLE, NL_T_ACCENT, 1, fc->title ? fc->title : W_TITLE);
    /* laid from the top, then again centred in the room left, unless the lines the middle
     * gives back would carry it past the footer */
    for (int k = 0; k < L->per && k < NL_SHOWN_MAX && top + k < e->nstories; k++)
        nl_meta(s_meta[k], sizeof s_meta[k], e, top + k, now);
    const int end = stories(s, fc, e, sel, top, L, NL_LIST_TOP);
    const int slack = NL_LIST_BOTTOM - end;
    if (slack > 8 && stories(s, fc, e, sel, top, L, NL_LIST_TOP + slack / 2) > NL_LIST_BOTTOM)
        stories(s, fc, e, sel, top, L, NL_LIST_TOP);
    put(s, fc, NL_FOOT, NL_FOOT_Y, NL_F_FOOT, foot_tone, 1, foot);
}

/* The fitted text ends in a "..." its source does not: words were left out. */
static bool ends_cut(const char *fitted, const char *src)
{
    const size_t n = strlen(fitted), m = strlen(src);
    const bool dots = n >= 3 && !strcmp(fitted + n - 3, "...");
    return dots && !(m >= 3 && !strcmp(src + m - 3, "..."));
}

/* The card from y down, its summary in at most `most` lines; answers where it ends. */
static int card_at(nl_screen_t *s, const nl_faces_t *fc, const ne_t *e, int sel, int64_t now, int y, int most)
{
    const ne_story_t *st = NE_STORY(e, sel);
    const int hl = fc->f[NL_F_HEAD].lh, bl = fc->f[NL_F_BODY].lh;
    y += put(s, fc, NL_CHEAD, y, NL_F_HEAD, NL_T_ACCENT, 4, st->title) * hl;
    char meta[64];
    nl_meta(meta, sizeof meta, e, sel, now);
    y += put(s, fc, NL_CMETA, y + 2, NL_F_META, NL_T_QUIET, 1, meta) * fc->f[NL_F_META].lh + 10;
    int room = (NL_CARD_BOTTOM - y) / bl;
    if (room > most) room = most;
    return y + put(s, fc, NL_CBODY, y, NL_F_BODY, NL_T_NORMAL, room, st->sum) * bl;
}

void nl_card(nl_screen_t *s, const nl_faces_t *fc, const ne_t *e, int sel, int64_t now)
{
    clear(s);
    if (sel < 0 || sel >= e->nstories) return;
    /* from the top; then centred in what is left, as long as nothing is lost by it */
    const int end = card_at(s, fc, e, sel, now, NL_CARD_TOP, NL_BODY_LINES);
    const int lines = s->b[NL_CBODY].lines, slack = NL_CARD_BOTTOM - end;
    const bool cut = ends_cut(s->body, NE_STORY(e, sel)->sum);
    if (slack > 1) {
        const int e2 = card_at(s, fc, e, sel, now, NL_CARD_TOP + slack / 2, lines);
        if (e2 > NL_CARD_BOTTOM || ends_cut(s->body, NE_STORY(e, sel)->sum) != cut)
            card_at(s, fc, e, sel, now, NL_CARD_TOP, NL_BODY_LINES);
    }
    char count[24];
    snprintf(count, sizeof count, W_COUNT, sel + 1, e->nstories);
    put(s, fc, NL_CCOUNT, NL_FOOT_Y, NL_F_FOOT, NL_T_QUIET, 1, count);
}

void nl_message(nl_screen_t *s, const nl_faces_t *fc, const char *l1, const char *l2, int tone2)
{
    clear(s);
    put(s, fc, NL_TITLE, NL_TITLE_Y, NL_F_TITLE, NL_T_ACCENT, 1, fc->title ? fc->title : W_TITLE);
    const int y = 196;
    const int got = put(s, fc, NL_MSG1, y, NL_F_HEAD, NL_T_NORMAL, 2, l1);
    put(s, fc, NL_MSG2, y + got * fc->f[NL_F_HEAD].lh + 8, NL_F_META, tone2, 3, l2);
}
