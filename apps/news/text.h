/* text.h: a story's words for the glass (docs/news-app.md §4).
 *
 * The orb's fonts carry ASCII (the system faces, orb_cv_text) or ASCII and the Latin marks (a
 * theme's), so a publisher's UTF-8 is folded to ASCII once, when a story lands: accented
 * letters to their base letter, typographic quotes, dashes and spaces to plain ones, and the
 * characters that only steer text (controls, bidi overrides, zero-width joiners, soft
 * hyphens, variation selectors) dropped, so a headline can neither reorder itself nor hide
 * words. A letter with no ASCII form reads '?'. Invalid UTF-8 is dropped byte by byte.
 *
 * Then each line is fitted to the width the glass has at its height: words wrapped, a word
 * wider than the line broken, and the last line ending in "..." when the story goes on.
 * Widths come from an advance table per face (the system faces' are in faces.h; a theme's
 * ride its values). Pure C: tools/host_news_test.py compiles it as it stands. */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* A face: px per byte 0x20..0x7E, and the line height. */
typedef struct {
    const uint8_t *adv;        /* 95 entries */
    int16_t        lh;         /* px from one line's top to the next's */
} nt_face_t;

/* cp as UTF-8 into u (4 bytes); answers the byte count, 0 for a code point it refuses. */
int  nt_utf8(uint32_t cp, char *u);
/* UTF-8 `src` folded to printable ASCII in dst (cap bytes, NUL included), white space
 * collapsed and trimmed. Answers true when src did not fit. */
bool nt_fold(char *dst, size_t cap, const char *src);
/* The same, and a cut one ends on a word with "..." (still within cap). */
void nt_fold_cut(char *dst, size_t cap, const char *src);

/* The width of n bytes of s in face f, px. */
int  nt_w(const nt_face_t *f, const char *s, size_t n);
/* s wrapped into at most `lines` lines, line i no wider than maxw[i] px, joined by '\n' in
 * out (cap bytes). The last line ends "..." when words are left over. Answers the lines used
 * (0 for an empty s). */
int  nt_wrap(const nt_face_t *f, const char *s, const int16_t *maxw, int lines, char *out, size_t cap);

/* The width the round glass leaves at row y, px, for a glass of radius r about (r, r),
 * less `edge` px each side; 0 past the pole. The lines' widths come from this. */
int  nt_chord(int y, int r, int edge);

/* "just now", "12 min ago", "3 h ago", "2 d ago" for a story from `when` seen at `now` (unix
 * seconds); "" when either is unknown or the story is from the future past a few minutes
 * (a clock that has not synced). */
void nt_age(char *out, size_t cap, int64_t now, int64_t when);
