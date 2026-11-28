/**
 * news: a feed reader for the orb (docs/news-app.md).
 *
 * The orb reads the publishers' own public RSS and Atom feeds itself, over HTTPS, one request
 * at a time (engine.c); no Orb Studio server is involved. The owner picks publishers and
 * topics from a built-in catalogue (catalog.h), how many headlines stand on the glass and how
 * often the feeds are read; the OS draws those settings from app.json.
 *
 * The dial (apps/README.md, "The knob"): home is the newest story at the top of the list;
 * turning anticlockwise moves down the list to older stories, as in the orb's own menus (greg,
 * 2026-11-28); the ends stop, a fast spin stops on
 * home and 20 s without a turn returns there. A press opens the selected story's summary;
 * turning there moves to the next or previous story's summary, and a press returns to the list. A hold leaves the app (the OS).
 *
 * Every story says whose it is and how old ("BBC, 12 min ago"). The words are words.h's.
 *
 * Two faces draw the same screen (layout.c): the app's own, on a canvas in the system faces,
 * when no theme is bound; and a theme's (the editor's: Scope, Paper and the owner's own), whose labels draw
 * each block in the theme's fonts, fitted with the widths the theme's values carry.
 */
#include "orb.h"
#include "orb_dial.h"
#include "orb_stage.h"

#include "engine.h"
#include "faces.h"
#include "layout.h"
#include "words.h"

#define TICK_MS       1000
/* The OS gives every entry point 250 ms of wall time (main/app/orb_app_wasm.c
 * ORB_WASM_CALL_BUDGET_MS) and marks an app FAILED after two overruns. A service pass works in
 * steps of bounded size (engine.h ne_step) and stops starting new ones after SLICE_US, a tenth
 * of the budget, so one pass ends well inside it whatever the feed. */
#define SLICE_US      25000
#define SLICE_BYTES   512

/* The app's own face, when no theme is bound: the system faces on one canvas. */
#define C_BG     0x0B0F14
#define C_TEXT   0xE8EDF2
#define C_ACCENT 0xFFC857
#define C_QUIET  0x8A96A3
#define C_WARN   0xFF8A5C
#define C_RULE   0x26313D

static ne_t        s_ne;
static nl_screen_t s_scr;
static nl_faces_t  s_faces;
static int32_t     s_cv;
static bool        s_visible, s_dirty = true, s_card;
static int         s_top, s_ladder;
static uint32_t    s_hash;                /* the selected story, by identity */
static uint32_t    s_cfg_gen, s_units_gen, s_ne_gen;
static int64_t     s_minute;              /* the wall minute the ages were drawn at */
static int64_t     s_last_input_ms;
static orb_units_t s_units;
static orb_dial_t  s_dial = { .lo = 0, .hi = 0, .idle_ms = ORB_DIAL_IDLE_MS };
static uint32_t    s_logged_requests;

/* A theme (orb_stage.h): its labels by layout block, the dot, the card's rule and the masthead's,
 * the card summary's own labels when its face is not the headlines', and its fonts' widths (the
 * values: layout 1, or layout 2 with the masthead's own word after them). */
#define MARK_SLOT  28
#define RULE_SLOT  29
#define MAST_SLOT  30
#define CARRY0     31          /* 31..34: the summary's own labels (the editor bakes them when the */
#define CARRY_N    4           /* summary's face is not the headlines'), else the headlines carry it */
#define ROWS_N     (CARRY0 + CARRY_N)
#define VALUES_VER  1
#define VALUES_VER2 2
typedef struct {
    uint8_t pad, n;
    struct { uint8_t lh; uint8_t adv[95]; } f[NL_F_N];
} news_values_t;
typedef struct {
    news_values_t v;
    uint8_t len;               /* layout 2: the masthead's word, len bytes of printable ASCII */
    char    text[NL_MAST_MAX];
} news_values2_t;
static orb_stage_info_t s_stage;
static news_values2_t   V2;
#define V (V2.v)
static char    s_mast[NL_MAST_MAX + 1];
static bool    s_themed, s_reread, s_carried;
static int32_t s_lab[ROWS_N], s_lab_top[ROWS_N], s_lab_h[ROWS_N];
static int32_t s_extra[3], s_extra_cx[3], s_extra_cy[3];   /* the dot, the card's rule, the masthead's */

static int64_t up_ms(void) { return orb_uptime_us() / 1000; }
static int64_t wall(void)
{
    int64_t s;
    int32_t ns;
    return orb_now(&s, &ns) ? s : 0;
}

/* ---- the network, for the engine ----------------------------------------------------- */

static int32_t net_request(void *u, const char *url, const char *h)
{
    (void)u;
    return orb_net_request(ORB_GET, url, h, NULL, 0, NULL);
}
static int32_t net_info(void *u, ne_info_t *o)
{
    (void)u;
    orb_net_info_t ni;
    const int32_t r = orb_net_info(&ni);
    if (r != ORB_OK) return r;
    o->state = ni.state;
    o->status = ni.status;
    o->len = ni.len;
    o->retry_after_s = ni.retry_after_s;
    o->err = ni.err;
    return 0;
}
static int32_t net_read(void *u, uint32_t off, void *buf, uint32_t cap) { (void)u; return orb_net_read(off, buf, cap); }
static int32_t net_header(void *u, const char *n, char *buf, uint32_t cap) { (void)u; return orb_net_header(n, buf, cap); }
static void    net_release(void *u) { (void)u; orb_net_free(); }

static const ne_net_t NET = { NULL, net_request, net_info, net_read, net_header, net_release };

/* ---- settings ------------------------------------------------------------------------ */

static const uint8_t EVERY_MIN[4] = { 10, 15, 30, 60 };

static void load_settings(void)
{
    int32_t pubs = 1, topics = 1, lines = 0, every = 1;
    orb_cfg_get("pubs", &pubs);
    orb_cfg_get("topics", &topics);
    orb_cfg_get("lines", &lines);
    orb_cfg_get("every", &every);
    s_ladder = lines >= 0 && lines <= 2 ? lines : 0;
    if (every < 0 || every > 3) every = 1;
    s_cfg_gen = orb_cfg_gen();
    ne_configure(&s_ne, (uint32_t)pubs, (uint32_t)topics, EVERY_MIN[every], up_ms());
    orb_logf("news: %d feeds, %d on the glass, every %d min", s_ne.nfeeds,
             NL_LADDER[s_ladder].per, EVERY_MIN[every]);
}

/* ---- the selection ------------------------------------------------------------------- */

static int find_hash(uint32_t h)
{
    for (int i = 0; i < s_ne.nstories; i++) if (NE_STORY(&s_ne, i)->hash == h) return i;
    return -1;
}

/* The list moved under the dial (a feed landed): keep the selected story where it went, and
 * the dial's ends on the stories there are. */
static void dial_sync(void)
{
    const int n = s_ne.nstories;
    orb_dial_range(&s_dial, 0, n > 0 ? n - 1 : 0);
    if (s_dial.pos && s_hash) {
        const int i = find_hash(s_hash);
        if (i >= 0) s_dial.pos = i;
        else if (s_dial.pos >= n) s_dial.pos = n > 0 ? n - 1 : 0;
    }
    if (s_card && !n) s_card = false;
    s_hash = n ? NE_STORY(&s_ne, s_dial.pos)->hash : 0;
    s_top = nl_top(s_dial.pos, s_top, n, s_ladder);
}

static void go_home(void)
{
    orb_dial_home(&s_dial);
    s_card = false;
    s_top = 0;
    s_hash = s_ne.nstories ? NE_STORY(&s_ne, 0)->hash : 0;
    s_dirty = true;
}

/* ---- words --------------------------------------------------------------------------- */

static const char *const TOPIC_NAME[7] = { W_TOPIC_0, W_TOPIC_1, W_TOPIC_2, W_TOPIC_3, W_TOPIC_4, W_TOPIC_5, W_TOPIC_6 };
static const char *const WHY[] = { "", W_P_OFFLINE, W_P_TOO_BIG, W_P_MOVED, W_P_GONE, W_P_REFUSED,
                                   W_P_SERVER, W_P_NOT_FEED, W_P_NO_ROOM };

/* "BBC World", "BBC Sport" (not "BBC Sport Sport"): the source, and the topic when the source
 * does not already say it. */
static const char *feed_name(int cat)
{
    static char b[48];
    const char *src = ne_source(cat), *top = TOPIC_NAME[ne_feed_topic(cat)];
    const size_t n = strlen(src), m = strlen(top);
    if (n >= m && !memcmp(src + n - m, top, m)) return src;
    if (n >= 6 && !memcmp(src + n - 6, "Sports", 6) && !strcmp(top, W_TOPIC_2)) return src;
    snprintf(b, sizeof b, "%s %s", src, top);
    return b;
}

static void problem_line(char *out, uint32_t cap, int fi)
{
    const ne_feed_t *f = &s_ne.feeds[fi];
    snprintf(out, cap, "%s: %s", feed_name(f->cat), f->problem < sizeof WHY / sizeof WHY[0] ? WHY[f->problem] : "");
}

static void footer(char *out, uint32_t cap, int *tone)
{
    char t[12] = "";
    orb_tm_t tm;
    if (s_ne.updated_wall && orb_localtime(s_ne.updated_wall, &tm) == ORB_OK)
        orb_time_text(t, tm.hour, tm.min, &s_units);
    int first = -1;
    const int bad = ne_failing(&s_ne, &first);
    *tone = bad ? NL_T_WARNING : NL_T_QUIET;
    if (bad == 1) snprintf(out, cap, W_FEED_FAILING, t);
    else if (bad) snprintf(out, cap, W_FEEDS_FAILING, t, bad);
    else if (t[0]) snprintf(out, cap, W_UPDATED, t);
    else out[0] = 0;
    if (bad && !t[0]) {                   /* no time to give: just the trouble */
        if (bad == 1) problem_line(out, cap, first);
        else snprintf(out, cap, W_N_FEEDS_FAILING, bad);
    }
}

/* ---- the screen ---------------------------------------------------------------------- */

static void compose(void)
{
    const int st = ne_state(&s_ne);
    const int64_t now = wall();
    if (st == NE_S_STORIES) {
        if (s_card) nl_card(&s_scr, &s_faces, &s_ne, s_dial.pos, now);
        else {
            char foot[80];
            int tone;
            footer(foot, sizeof foot, &tone);
            nl_list(&s_scr, &s_faces, &s_ne, s_dial.pos, s_top, s_ladder, now, foot, tone);
        }
        return;
    }
    char why[80] = "";
    int first = -1;
    switch (st) {
    case NE_S_NO_PICKS: nl_message(&s_scr, &s_faces, W_NO_PICKS_1, W_NO_PICKS_2, NL_T_QUIET); break;
    case NE_S_NO_FEED:  nl_message(&s_scr, &s_faces, W_NO_FEED_1, W_NO_FEED_2, NL_T_QUIET); break;
    case NE_S_OFFLINE:  nl_message(&s_scr, &s_faces, W_WHY_OFFLINE, W_WHY_OFFLINE_2, NL_T_WARNING); break;
    case NE_S_FAILED:
        if (ne_failing(&s_ne, &first) && first >= 0) problem_line(why, sizeof why, first);
        nl_message(&s_scr, &s_faces, W_WHY_FAILED, why[0] ? why : W_WHY_FAILED_2, NL_T_WARNING);
        break;
    case NE_S_EMPTY:    nl_message(&s_scr, &s_faces, W_EMPTY, "", NL_T_QUIET); break;
    default:            nl_message(&s_scr, &s_faces, W_FETCHING, "", NL_T_QUIET); break;
    }
}

static const int32_t FONT_OF[NL_F_N] = { ORB_FONT_28, ORB_FONT_18, ORB_FONT_14, ORB_FONT_14, ORB_FONT_18, ORB_FONT_14 };

static uint32_t colour(int tone)
{
    return tone == NL_T_ACCENT ? C_ACCENT : tone == NL_T_WARNING ? C_WARN : tone == NL_T_QUIET ? C_QUIET : C_TEXT;
}

static void draw_canvas(void)
{
    orb_cv_fill(s_cv, C_BG);
    for (int i = 0; i < NL_N; i++) {
        const nl_block_t *b = &s_scr.b[i];
        if (!b->lines) continue;
        const nt_face_t *f = &s_faces.f[b->face];
        const char *t = i == NL_CBODY ? s_scr.body : b->text;
        char line[NL_TEXT_MAX];
        int k = 0;
        for (const char *l = t; l && k < b->lines; k++) {
            const char *nl = strchr(l, '\n');
            const size_t n = nl ? (size_t)(nl - l) : strlen(l);
            snprintf(line, sizeof line, "%.*s", (int)n, l);
            orb_cv_text(s_cv, NL_R - NL_MAXW / 2, b->y + k * f->lh, NL_MAXW, FONT_OF[b->face] | ORB_CV_CENTER,
                        colour(b->tone), line);
            l = nl ? nl + 1 : NULL;
        }
    }
    if (s_scr.b[NL_TITLE].lines) {        /* a rule under the masthead */
        const int y = NL_TITLE_Y + s_faces.f[NL_F_TITLE].lh + 6;
        orb_cv_line(s_cv, NL_R - 60, y, NL_R + 60, y, C_RULE);
    }
    if (s_scr.b[NL_CMETA].lines) {        /* and one under the card's source line */
        const int y = s_scr.b[NL_CMETA].y + s_faces.f[NL_F_META].lh + 3;
        orb_cv_line(s_cv, NL_R - 90, y, NL_R + 90, y, C_RULE);
    }
    if (s_scr.mark_y >= 0 && !s_card) {   /* the selection: a dot by its first line */
        const nl_block_t *b = NULL;
        for (int k = 0; k < NL_SHOWN_MAX; k++)
            if (s_scr.b[NL_HEAD0 + k].lines && s_scr.b[NL_HEAD0 + k].y == s_scr.mark_y) b = &s_scr.b[NL_HEAD0 + k];
        if (b) {
            const nt_face_t *f = &s_faces.f[b->face];
            const char *nl = strchr(b->text, '\n');
            const int w = nt_w(f, b->text, nl ? (size_t)(nl - b->text) : strlen(b->text));
            orb_cv_disc(s_cv, NL_R - w / 2 - 10, b->y + f->lh / 2, 3, C_ACCENT);
        }
    }
    orb_cv_flush(s_cv);
}

/* The theme's rows, read again after every arrival: at a boot the app builds before its
 * theme is bound, so the rows orb_init saw may not be the ones on the glass (flights' rule). */
static void theme_rows(void)
{
    for (int i = 0; i < ROWS_N; i++) s_lab[i] = -1;
    for (int k = 0; k < 3; k++) s_extra[k] = -1;
    for (int32_t i = 0; i < CLK_ROW_MAX; i++) {
        clk_row_t r;
        if (orb_stage_row(i, &r) != ORB_OK) continue;
        if (r.shape == CLK_SHAPE_TEXT && (r.tag < NL_N || (r.tag >= CARRY0 && r.tag < ROWS_N))) {
            s_lab[r.tag] = i;
            s_lab_top[r.tag] = r.spr.centery - r.spr.pivoty;
            s_lab_h[r.tag] = r.spr.h;
        } else if (r.tag >= MARK_SLOT && r.tag <= MAST_SLOT) {
            s_extra[r.tag - MARK_SLOT] = i;
            s_extra_cx[r.tag - MARK_SLOT] = r.spr.centerx;
            s_extra_cy[r.tag - MARK_SLOT] = r.spr.centery;
        }
    }
    s_carried = true;
    for (int k = 0; k < CARRY_N; k++) s_carried = s_carried && s_lab[CARRY0 + k] >= 0;
}

/* The theme's fonts' widths, as the app fits its words to them. False when the theme carries
 * none of this layout (then its labels cannot be trusted to fit, and the app's own face draws). */
static bool theme_values(void)
{
    uint32_t ver = 0;
    memset(&V2, 0, sizeof V2);
    const uint32_t n = orb_stage_values(&V2, sizeof V2, &ver);
    bool ok = V.n == NL_F_N && ((ver == VALUES_VER && n == sizeof V) ||
                                (ver == VALUES_VER2 && V2.len >= 1 && V2.len <= NL_MAST_MAX && n == sizeof V + 1u + V2.len));
    for (uint32_t i = 0; ok && ver == VALUES_VER2 && i < V2.len; i++)
        ok = V2.text[i] >= 0x20 && V2.text[i] <= 0x7E;   /* the theme's fonts draw ASCII alone */
    if (!ok) {
        orb_logf("news: the theme's values are layout %u, %u B: not this app's", (unsigned)ver, (unsigned)n);
        return false;
    }
    for (int k = 0; k < NL_F_N; k++) s_faces.f[k] = (nt_face_t){ V.f[k].adv, V.f[k].lh };
    s_faces.title = NULL;
    if (ver == VALUES_VER2) {
        memcpy(s_mast, V2.text, V2.len);
        s_mast[V2.len] = 0;
        s_faces.title = s_mast;
    }
    return true;
}

static void system_faces(void)
{
    s_faces.f[NL_F_TITLE] = (nt_face_t){ NF_ADV_28, NF_LH_28 };
    s_faces.f[NL_F_HEAD] = (nt_face_t){ NF_ADV_18, NF_LH_18 };
    s_faces.f[NL_F_HEAD_S] = (nt_face_t){ NF_ADV_14, NF_LH_14 };
    s_faces.f[NL_F_META] = (nt_face_t){ NF_ADV_14, NF_LH_14 };
    s_faces.f[NL_F_BODY] = (nt_face_t){ NF_ADV_18, NF_LH_18 };
    s_faces.f[NL_F_FOOT] = (nt_face_t){ NF_ADV_14, NF_LH_14 };
    s_faces.title = NULL;
}

static bool theme_whole(void)
{
    for (int i = 0; i < NL_N; i++) if (s_lab[i] < 0) return false;
    return true;
}

static void pose_extra(int k, bool on, int x, int y)
{
    if (s_extra[k] < 0) return;
    if (on) orb_stage_pose(s_extra[k], 0, x - s_extra_cx[k], y - s_extra_cy[k]);
    else orb_stage_pose(s_extra[k], ORB_STAGE_HIDDEN, 0, 0);
}

/* The first line's width of the selected headline, for the dot beside it. */
static int mark_x(const nt_face_t **fo)
{
    for (int k = 0; k < NL_SHOWN_MAX; k++) {
        const nl_block_t *b = &s_scr.b[NL_HEAD0 + k];
        if (!b->lines || b->y != s_scr.mark_y) continue;
        const nt_face_t *f = &s_faces.f[b->face];
        const char *nl = strchr(b->text, '\n');
        *fo = f;
        return NL_R - nt_w(f, b->text, nl ? (size_t)(nl - b->text) : strlen(b->text)) / 2 - 10;
    }
    return -1;
}

/* A label holds at most LABEL_TEXT_MAX bytes (main/stage/orb_stage.c: 192 with its NUL; the
 * rest is cut), so a card's summary (up to 12 lines, ~550 bytes) rides several: its own label,
 * then the headline labels, which the card does not use, each taking as many whole lines as its
 * box and that limit allow, posed to where those lines stand. A theme whose summary has a face
 * of its own carries four labels of that face for it (CARRY0..), and those carry it instead. */
#define LABEL_TEXT_MAX 191
static const int8_t CARRIERS[] = { NL_CBODY, NL_HEAD0, NL_HEAD0 + 1, NL_HEAD0 + 2, NL_HEAD0 + 3, NL_HEAD0 + 4 };
static const int8_t CARRIERS_OWN[] = { NL_CBODY, CARRY0, CARRY0 + 1, CARRY0 + 2, CARRY0 + 3 };

static void stage_body(void)
{
    const nl_block_t *b = &s_scr.b[NL_CBODY];
    const int lh = s_faces.f[NL_F_BODY].lh;
    const char *p = s_scr.body;
    int line = 0;
    const int8_t *carry = s_carried ? CARRIERS_OWN : CARRIERS;
    const size_t ncarry = s_carried ? sizeof CARRIERS_OWN : sizeof CARRIERS;
    for (size_t c = 0; c < ncarry; c++) {
        const int row = carry[c];
        const int room = lh > 0 ? (s_lab_h[row] - 2 * V.pad) / lh : 0;
        char chunk[LABEL_TEXT_MAX + 1];
        size_t n = 0;
        int took = 0;
        while (b->lines && *p && took < room) {
            const char *nl = strchr(p, '\n');
            const size_t len = nl ? (size_t)(nl - p) : strlen(p);
            if (n + (n ? 1 : 0) + len > LABEL_TEXT_MAX) break;
            if (n) chunk[n++] = '\n';
            memcpy(chunk + n, p, len);
            n += len;
            took++;
            p = nl ? nl + 1 : p + len;
        }
        chunk[n] = 0;
        if (!took) { if (row == NL_CBODY || row >= CARRY0 || !s_scr.b[row].lines) orb_stage_pose(s_lab[row], ORB_STAGE_HIDDEN, 0, 0); continue; }
        orb_stage_text(s_lab[row], chunk, ORB_TONE_NORMAL);
        orb_stage_pose(s_lab[row], 0, 0, b->y + line * lh - V.pad - s_lab_top[row]);
        line += took;
    }
}

static void draw_stage(void)
{
    for (int i = 0; i < NL_N; i++) {
        const nl_block_t *b = &s_scr.b[i];
        if (i == NL_CBODY) continue;
        if (!b->lines) { orb_stage_pose(s_lab[i], ORB_STAGE_HIDDEN, 0, 0); continue; }
        /* a headline in the small face (ten on the glass) is the label's warning and quiet tones */
        const int tone = b->face == NL_F_HEAD_S ? (b->tone == NL_T_ACCENT ? ORB_TONE_QUIET : ORB_TONE_WARNING) : b->tone;
        orb_stage_text(s_lab[i], b->text, tone);
        orb_stage_pose(s_lab[i], 0, 0, b->y - V.pad - s_lab_top[i]);
    }
    stage_body();                         /* after the headlines: on a card it reuses their labels */
    const nt_face_t *f = NULL;
    const int mx = s_scr.mark_y >= 0 ? mark_x(&f) : -1;
    pose_extra(0, mx >= 0, mx, s_scr.mark_y + (f ? f->lh / 2 : 0));
    pose_extra(1, s_scr.b[NL_CMETA].lines, NL_R, s_scr.b[NL_CMETA].y + s_faces.f[NL_F_META].lh + 3);
    pose_extra(2, s_scr.b[NL_TITLE].lines, NL_R, NL_TITLE_Y + s_faces.f[NL_F_TITLE].lh + 6);
}

static void redraw(void)
{
    if (!s_visible) return;               /* off the glass nothing is drawn */
    if (s_themed && s_reread) return;     /* the theme's rows are read at its first frame */
    s_dirty = false;
    compose();
    if (s_themed) draw_stage();
    else draw_canvas();
}

/* ---- the entry points ---------------------------------------------------------------- */

ORB_EXPORT("orb_init") int32_t orb_init(void)
{
    (void)ORB_ICON();
    orb_knob_dial();
    system_faces();
    s_themed = orb_stage_open(&s_stage) == ORB_OK && !s_stage.base;
    if (s_themed) {
        theme_rows();
        s_themed = theme_whole() && theme_values();
        if (!s_themed) { orb_log("news: the theme is not a news layout: the app's own face"); system_faces(); }
    }
    if (!s_themed) {
        s_cv = orb_cv_create(0, ORB_SCREEN_W, ORB_SCREEN_H);
        if (!s_cv) return ORB_ERR_NO_MEM;
    }
    orb_units(&s_units);
    s_units_gen = orb_units_gen();
    ne_init(&s_ne, &NET);
    load_settings();
    orb_logf("news ready: %d feeds in the catalogue, %s", ne_feed_count(), s_themed ? "the theme's labels" : "its own face");
    return ORB_OK;
}

static void set_visible(bool v)
{
    s_visible = v;
    orb_set_beat(v && !s_themed ? TICK_MS : 0);   /* a theme's stage ticks it every frame */
    if (v) { s_dirty = true; s_reread = s_themed; }
}

ORB_EXPORT("orb_activate") void orb_activate(void) { go_home(); set_visible(true); redraw(); }
ORB_EXPORT("orb_resume") void orb_resume(void) { set_visible(true); redraw(); }
ORB_EXPORT("orb_show") void orb_show(void) { set_visible(true); redraw(); }
ORB_EXPORT("orb_suspend") void orb_suspend(void) { set_visible(false); }

ORB_EXPORT("orb_set_armed") int32_t orb_set_armed(int32_t armed)
{
    if (!armed) go_home();
    return armed;
}

ORB_EXPORT("orb_input") void orb_input(int32_t delta, int32_t pressed)
{
    s_last_input_ms = up_ms();
    bool moved = false;
    if (pressed && s_ne.nstories) { s_card = !s_card; moved = true; }
    if (delta) {
        /* anticlockwise goes down the list, as the orb's menus do; reading a story, a turn
         * moves to the next or previous story and stays in the reading view, and only a
         * press goes back to the list (owner 2026-11-28) */
        orb_dial_range(&s_dial, 0, s_ne.nstories > 0 ? s_ne.nstories - 1 : 0);
        /* in the list anticlockwise goes down (older); reading a story, clockwise goes to the
         * next (older) story and anticlockwise to the previous one (owner 2026-11-28) */
        moved |= orb_dial_turn(&s_dial, s_card ? delta : -delta, s_last_input_ms);
        s_hash = s_ne.nstories ? NE_STORY(&s_ne, s_dial.pos)->hash : 0;
        s_top = nl_top(s_dial.pos, s_top, s_ne.nstories, s_ladder);
    }
    if (!moved) return;
    s_dirty = true;
    redraw();
}

ORB_EXPORT("orb_tick") void orb_tick(uint32_t now)
{
    (void)now;
    if (s_reread) {                       /* the stage's first frame: its rows are bound now */
        clk_row_t r0;
        if (orb_stage_row(0, &r0) != ORB_OK) return;
        theme_rows();
        (void)theme_values();             /* a theme landing restarts the app, so this is the same theme */
        s_reread = false;
        s_dirty = true;
    }
    if (s_dirty) redraw();
}

/* One line per request, when it has been handled: which feed, what came back. */
static void log_request(void)
{
    if (s_ne.requests == s_logged_requests || s_ne.phase != NE_IDLE || s_ne.last_cat < 0) return;
    s_logged_requests = s_ne.requests;
    orb_logf("news: %s: HTTP %d%s%s, %d stories in all", feed_name(s_ne.last_cat), (int)s_ne.last_status,
             s_ne.last_problem ? ", " : "", s_ne.last_problem < sizeof WHY / sizeof WHY[0] ? WHY[s_ne.last_problem] : "",
             s_ne.nstories);
}

ORB_EXPORT("orb_service") void orb_service(void)
{
    if (orb_cfg_gen() != s_cfg_gen) {
        const int was = s_ladder;
        load_settings();
        if (was != s_ladder) s_top = nl_top(s_dial.pos, 0, s_ne.nstories, s_ladder);
        s_dirty = true;
    }
    if (orb_units_gen() != s_units_gen) {
        orb_units(&s_units);
        s_units_gen = orb_units_gen();
        s_dirty = true;
    }
    /* the feed: start, land, or scan a slice of the body, never past SLICE_US */
    const int64_t t0 = orb_uptime_us();
    do {
        ne_step(&s_ne, up_ms(), wall(), SLICE_BYTES);
    } while ((s_ne.phase == NE_PARSE || s_ne.phase == NE_COMMIT) && orb_uptime_us() - t0 < SLICE_US);
    log_request();
    if (s_ne.gen != s_ne_gen) {
        s_ne_gen = s_ne.gen;
        dial_sync();
        s_dirty = true;
    }
    const int64_t m = wall() / 60;
    if (m != s_minute) { s_minute = m; s_dirty = true; }     /* the ages move on */
    if (orb_dial_idle(&s_dial, up_ms())) { s_card = false; s_top = 0; s_dirty = true; }
    if (s_card && up_ms() - s_last_input_ms > ORB_DIAL_IDLE_MS) { s_card = false; s_dirty = true; }
    /* The service only reads; the drawing is the tick's (the 1 s beat, or a theme's every frame)
     * and the knob's: a redraw is the other costly thing a call does, and no call does both. */
}
