/* layout.h: where every word of the news app's screen stands (docs/news-app.md §6).
 *
 * One layout for both faces: the app's own (orb_cv_text, the system faces) and a theme's
 * (its labels, in its fonts). The screen is a set of blocks, each a few lines of one face and
 * one tone, centred on the glass's middle column, every line cut to the chord the round glass
 * leaves at its height. main.c draws a block as lines on its canvas, or hands it to the
 * theme's label row of the same number, posed to the block's height.
 *
 * Pure C over engine.h and text.h, so tools/host_news_test.py checks that no line of any
 * screen leaves the glass, whatever the stories. */
#pragma once
#include <stdint.h>

#include "engine.h"
#include "text.h"

#define NL_GLASS   466
#define NL_R       233
#define NL_EDGE    10          /* px kept clear of the rim on each side of a line */
#define NL_MAXW    400         /* no line wider, even across the middle: it reads better */
#define NL_SHORT_W 296         /* a source line, the footer: a theme's narrower boxes (editor/news-bake.js) */
#define NL_TITLE_W 236
#define NL_COUNT_W 156

/* The faces a screen uses; a theme brings its own widths for each. */
enum { NL_F_TITLE, NL_F_HEAD, NL_F_HEAD_S, NL_F_META, NL_F_BODY, NL_F_FOOT, NL_F_N };

/* Tones, the theme's vocabulary (orb_stage.h ORB_TONE_*): a headline's own two pairs. */
enum { NL_T_NORMAL = 0, NL_T_ACCENT = 1, NL_T_WARNING = 2, NL_T_QUIET = 3 };

/* The blocks, numbered as the theme's label rows are (editor/news-bake.js labelPlan). */
enum {
    NL_HEAD0 = 0,              /* 0..9: the headlines on the glass, top to bottom */
    NL_META0 = 10,             /* 10..19: each one's "BBC, 12 min ago" */
    NL_TITLE = 20, NL_FOOT, NL_CHEAD, NL_CMETA, NL_CBODY, NL_CCOUNT, NL_MSG1, NL_MSG2,
    NL_N
};
#define NL_SHOWN_MAX 10

/* What each headline slot can hold, by how many are on the glass (the "lines" setting). */
typedef struct {
    int8_t  per;               /* stories on the glass */
    int8_t  lines;             /* lines a headline may take */
    int8_t  small;             /* headlines in the small face (NL_F_HEAD_S) */
} nl_ladder_t;
extern const nl_ladder_t NL_LADDER[3];   /* 3, 5 and 10 on the glass */

#define NL_LIST_TOP    80      /* the first story's top, at the highest */
#define NL_LIST_BOTTOM 402     /* the last story ends above this */
#define NL_TITLE_Y     34
#define NL_FOOT_Y      410
#define NL_CARD_TOP    64      /* the summary card's headline */
#define NL_CARD_BOTTOM 396     /* the card's last line ends above this */
#define NL_BODY_LINES  12      /* the card's summary at most: a theme's box holds 12 (editor/news-bake.js) */
#define NL_TEXT_MAX    224
#define NL_BODY_MAX    720

typedef struct {
    int16_t y;                 /* the block's top, px */
    uint8_t lines;             /* 0 = not shown */
    uint8_t face, tone;
    char    text[NL_TEXT_MAX]; /* its lines joined by '\n' (NL_CBODY uses body) */
} nl_block_t;

typedef struct {
    nl_block_t b[NL_N];
    char       body[NL_BODY_MAX];
    int16_t    mark_y;         /* the selected story's first line, -1 none */
} nl_screen_t;

/* The faces, and the masthead's word: a theme may name its own (values layout 2), else NULL and
 * the app's W_TITLE stands. */
#define NL_MAST_MAX 24         /* the masthead's own word, bytes of printable ASCII */
typedef struct { nt_face_t f[NL_F_N]; const char *title; } nl_faces_t;

/* The list: `sel` is the selected story, `top` the first story on the glass (main.c keeps it
 * so the selection is always shown), `ladder` 0..2. `foot` is the footer's words, already
 * made (the updated time or a problem). */
void nl_list(nl_screen_t *s, const nl_faces_t *fc, const ne_t *e, int sel, int top, int ladder,
             int64_t now, const char *foot, int foot_tone);
/* One story's card: its headline whole (as far as it fits), its source and age, its summary,
 * and "3 of 24" at the foot. */
void nl_card(nl_screen_t *s, const nl_faces_t *fc, const ne_t *e, int sel, int64_t now);
/* A screen of words alone: the title, then one or two lines in the middle (fetching, an
 * empty list, what went wrong). */
void nl_message(nl_screen_t *s, const nl_faces_t *fc, const char *l1, const char *l2, int tone2);
/* The first story on the glass for a selection, given the one before: it moves only as far
 * as it must to keep `sel` on the glass. */
int  nl_top(int sel, int top, int n, int ladder);
/* The widest line block `id` may hold, px (NL_MAXW, or a short line's box). */
int  nl_block_maxw(int id);
/* "BBC, 12 min ago" for story i. */
void nl_meta(char *out, uint32_t cap, const ne_t *e, int i, int64_t now);
