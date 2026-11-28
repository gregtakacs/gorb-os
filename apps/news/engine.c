/* engine.c: the news app's fetching and its stories. See engine.h. */
#include "engine.h"

#include <stdio.h>
#include <string.h>

#include "catalog.h"

const char *ne_source(int cat) { return cat >= 0 && cat < NEWS_FEED_N ? NEWS_FEEDS[cat].source : ""; }
const char *ne_feed_url(int cat) { return cat >= 0 && cat < NEWS_FEED_N ? NEWS_FEEDS[cat].url : ""; }
int ne_feed_count(void) { return NEWS_FEED_N; }
int ne_feed_topic(int cat) { return cat >= 0 && cat < NEWS_FEED_N ? NEWS_FEEDS[cat].topic : 0; }

void ne_init(ne_t *e, const ne_net_t *net)
{
    memset(e, 0, sizeof *e);
    if (net) e->net = *net;
    e->cur = -1;
    e->last_end_ms = -1;
    e->last_cat = -1;
    for (int i = 0; i < NE_POOL; i++) e->pool[i].cat = NE_FREE;
    e->interval_ms = 15u * 60000u;
}

/* ---- the pool ------------------------------------------------------------------------ */

static uint32_t title_hash(const char *s)
{
    uint32_t h = 2166136261u;
    for (; *s; s++) {
        char c = *s;
        if (c >= 'A' && c <= 'Z') c = (char)(c + 32);
        if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9'))) continue;
        h = (h ^ (uint8_t)c) * 16777619u;
    }
    return h;
}

/* a sorts before b: newer first, a dated story before an undated one, else arrival order */
static bool before(const ne_story_t *a, const ne_story_t *b)
{
    if (a->when != b->when) {
        if (!a->when) return false;
        if (!b->when) return true;
        return a->when > b->when;
    }
    return a->seq < b->seq;
}

/* A feed's stories out of the list: their slots freed, the order closed up (60 bytes). */
static void drop_cat(ne_t *e, int cat)
{
    int w = 0;
    for (int r = 0; r < e->nstories; r++) {
        ne_story_t *st = &e->pool[e->order[r]];
        if (st->cat == cat) { st->cat = NE_FREE; continue; }
        e->order[w++] = e->order[r];
    }
    e->nstories = w;
}

/* One story in: copied once into a free slot, its slot number placed in the order. Nothing
 * here moves a story; the most that moves is the order's 60 bytes. */
static void insert(ne_t *e, int cat, const nf_item_t *it)
{
    const uint32_t h = title_hash(it->title);
    for (int i = 0; i < e->nstories; i++)
        if (NE_STORY(e, i)->hash == h) return;    /* the same story from another feed */
    ne_story_t probe;
    probe.when = it->when;
    probe.seq = e->seq;
    if (e->nstories == NE_POOL) {                 /* full: the oldest goes, unless this is it */
        ne_story_t *old = NE_STORY(e, NE_POOL - 1);
        if (!before(&probe, old)) return;
        old->cat = NE_FREE;
        e->nstories--;
    }
    int slot = 0;
    while (slot < NE_POOL && e->pool[slot].cat != NE_FREE) slot++;
    if (slot == NE_POOL) return;                  /* cannot happen: one was freed above */
    ne_story_t *st = &e->pool[slot];
    st->cat = (uint8_t)cat;
    st->hash = h;
    st->seq = e->seq++;
    st->when = it->when;
    const size_t tn = strlen(it->title) + 1, sn = strlen(it->sum) + 1;
    memcpy(st->title, it->title, tn < sizeof st->title ? tn : sizeof st->title);
    memcpy(st->sum, it->sum, sn < sizeof st->sum ? sn : sizeof st->sum);
    int at = e->nstories;
    while (at > 0 && before(st, NE_STORY(e, at - 1))) {
        e->order[at] = e->order[at - 1];
        at--;
    }
    e->order[at] = (uint8_t)slot;
    e->nstories++;
}

static void count_stories(ne_t *e)
{
    for (int f = 0; f < e->nfeeds; f++) e->feeds[f].stories = 0;
    for (int i = 0; i < e->nstories; i++)
        for (int f = 0; f < e->nfeeds; f++)
            if (e->feeds[f].cat == NE_STORY(e, i)->cat && e->feeds[f].stories < 255) e->feeds[f].stories++;
}

/* ---- configuration ------------------------------------------------------------------- */

static void abort_fetch(ne_t *e)
{
    if (e->phase != NE_IDLE && e->net.release) e->net.release(e->net.u);
    e->phase = NE_IDLE;
    e->cur = -1;
}

void ne_configure(ne_t *e, uint32_t pubs, uint32_t topics, uint32_t interval_min, int64_t now_ms)
{
    if (interval_min < 10) interval_min = 10;     /* the politeness floor, whatever is stored */
    if (interval_min > 1440) interval_min = 1440;
    const uint32_t ival = interval_min * 60000u;
    static ne_feed_t old[NE_FEEDS_MAX];   /* not on the app's 8 KB stack */
    const int nold = e->nfeeds;
    memcpy(old, e->feeds, (size_t)nold * sizeof old[0]);
    const int cur_cat = e->cur >= 0 ? e->feeds[e->cur].cat : -1;
    e->nfeeds = 0;
    int keep_cur = -1;
    for (int c = 0; c < NEWS_FEED_N && e->nfeeds < NE_FEEDS_MAX; c++) {
        if (!news_feed_wanted(c, pubs, topics)) continue;
        ne_feed_t *f = &e->feeds[e->nfeeds];
        int k = -1;
        for (int i = 0; i < nold; i++) if (old[i].cat == c) k = i;
        if (k >= 0) {
            *f = old[k];
            /* a shorter interval brings a waiting feed forward; a backed-off one keeps its wait */
            if (!f->problem && f->read_ok && f->next_ms > f->last_try_ms + (int64_t)ival)
                f->next_ms = f->last_try_ms + (int64_t)ival;
        } else {
            memset(f, 0, sizeof *f);
            f->cat = (uint8_t)c;
            f->next_ms = now_ms;
        }
        if (c == cur_cat) keep_cur = e->nfeeds;
        e->nfeeds++;
    }
    for (int i = 0; i < nold; i++) {
        bool kept = false;
        for (int f = 0; f < e->nfeeds; f++) kept |= e->feeds[f].cat == old[i].cat;
        if (!kept) drop_cat(e, old[i].cat);
    }
    if (cur_cat >= 0 && keep_cur < 0) abort_fetch(e);
    else e->cur = keep_cur;
    e->pubs = pubs;
    e->topics = topics;
    e->interval_ms = ival;
    count_stories(e);
    e->gen++;
}

/* ---- one request --------------------------------------------------------------------- */

void ne_headers(const ne_feed_t *f, char *out, uint32_t cap)
{
    int n = snprintf(out, cap, "Accept: application/rss+xml, application/atom+xml, application/xml, text/xml");
    if (n < 0 || (uint32_t)n >= cap) { if (cap) out[0] = 0; return; }
    if (f->etag[0]) {
        const int k = snprintf(out + n, cap - (uint32_t)n, "\nIf-None-Match: %s", f->etag);
        if (k > 0 && (uint32_t)(n + k) < cap) n += k; else out[n] = 0;
    }
    if (f->lastmod[0]) {
        const int k = snprintf(out + n, cap - (uint32_t)n, "\nIf-Modified-Since: %s", f->lastmod);
        if (k > 0 && (uint32_t)(n + k) < cap) n += k; else out[n] = 0;
    }
}

static int pick(const ne_t *e, int64_t now_ms)
{
    int best = -1;
    for (int i = 0; i < e->nfeeds; i++) {
        const ne_feed_t *f = &e->feeds[i];
        if (f->next_ms > now_ms) continue;
        if (best < 0 || f->next_ms < e->feeds[best].next_ms) best = i;
    }
    return best;
}

static void failed(ne_t *e, ne_feed_t *f, int problem, uint32_t retry_after_s, int64_t now_ms)
{
    uint32_t wait;
    if (problem == NP_TOO_BIG || problem == NP_MOVED || problem == NP_GONE) {
        wait = NE_REST_MS;
    } else if (problem == NP_NO_ROOM) {
        wait = 60000u;
    } else {
        f->backoff_ms = f->backoff_ms ? (f->backoff_ms * 2 > NE_BACKOFF_MAX ? NE_BACKOFF_MAX : f->backoff_ms * 2)
                                      : NE_BACKOFF0_MS;
        wait = f->backoff_ms;
    }
    if (retry_after_s) {
        if (retry_after_s > NE_RETRY_MAX_S) retry_after_s = NE_RETRY_MAX_S;
        if (retry_after_s * 1000u > wait) wait = retry_after_s * 1000u;
    }
    f->problem = (uint8_t)problem;
    if (f->fails < 255) f->fails++;
    f->next_ms = now_ms + wait;
    e->gen++;
}

static void read_ok(ne_t *e, ne_feed_t *f, int64_t now_ms, int64_t wall)
{
    f->problem = NP_NONE;
    f->fails = 0;
    f->backoff_ms = 0;
    f->read_ok = 1;
    f->next_ms = now_ms + (int64_t)e->interval_ms;
    if (wall) { f->ok_wall = wall; e->updated_wall = wall; }
    e->gen++;
}

/* The validators the answer carried, kept for the next request. One too long for the
 * request's header room is not kept (the feed is then simply read again). */
static void keep_validators(ne_t *e, ne_feed_t *f)
{
    char v[128];
    int32_t n = e->net.header ? e->net.header(e->net.u, "ETag", v, sizeof v) : -1;
    if (n > 0 && n < NE_ETAG_MAX) memcpy(f->etag, v, (size_t)n + 1); else f->etag[0] = 0;
    n = e->net.header ? e->net.header(e->net.u, "Last-Modified", v, sizeof v) : -1;
    if (n > 0 && n < NE_LASTMOD_MAX) memcpy(f->lastmod, v, (size_t)n + 1); else f->lastmod[0] = 0;
    /* a value with a line break would be a second header: never sent */
    if (strchr(f->etag, '\n') || strchr(f->etag, '\r')) f->etag[0] = 0;
    if (strchr(f->lastmod, '\n') || strchr(f->lastmod, '\r')) f->lastmod[0] = 0;
}

static bool take_item(void *ctx, const nf_item_t *it)
{
    ne_t *e = ctx;
    if (e->nstage < NE_PER_FEED) e->stage[e->nstage++] = *it;
    return e->nstage < NE_PER_FEED;
}

static void end_request(ne_t *e, int64_t now_ms)
{
    if (e->cur >= 0) { e->last_cat = e->feeds[e->cur].cat; e->last_problem = e->feeds[e->cur].problem; }
    if (e->net.release) e->net.release(e->net.u);
    e->phase = NE_IDLE;
    e->cur = -1;
    e->last_end_ms = now_ms;
}

static void start(ne_t *e, int64_t now_ms)
{
    if (e->last_end_ms >= 0 && now_ms - e->last_end_ms < (int64_t)NE_GAP_MS) return;
    const int i = pick(e, now_ms);
    if (i < 0) return;
    ne_feed_t *f = &e->feeds[i];
    char h[NE_HDRS_MAX + 1];
    ne_headers(f, h, sizeof h);
    f->tried = 1;
    f->last_try_ms = now_ms;
    if (!e->net.request || e->net.request(e->net.u, NEWS_FEEDS[f->cat].url, h) != 0) {
        failed(e, f, NP_NO_ROOM, 0, now_ms);
        e->last_end_ms = now_ms;
        return;
    }
    e->requests++;
    e->cur = i;
    e->phase = NE_WAIT;
    e->gen++;                                     /* "Fetching..." may now be true */
}

static int problem_of(const ne_info_t *in)
{
    if (in->state == NE_NET_FAILED) return in->err == NE_ERR_INVALID_SIZE ? NP_TOO_BIG : NP_OFFLINE;
    const int s = in->status;
    if (s >= 300 && s < 400) return NP_MOVED;
    if (s == 404 || s == 410) return NP_GONE;
    if (s == 401 || s == 403 || s == 429) return NP_REFUSED;
    return NP_SERVER;
}

static void landed(ne_t *e, int64_t now_ms, int64_t wall)
{
    ne_info_t in;
    memset(&in, 0, sizeof in);
    if (!e->net.info || e->net.info(e->net.u, &in) != 0 || in.state == NE_NET_BUSY) return;
    ne_feed_t *f = &e->feeds[e->cur];
    e->last_status = in.status;
    if (in.state == NE_NET_DONE && in.status == 304) {
        read_ok(e, f, now_ms, wall);
        end_request(e, now_ms);
        return;
    }
    if (in.state != NE_NET_DONE || in.status != 200) {
        failed(e, f, problem_of(&in), in.retry_after_s, now_ms);
        end_request(e, now_ms);
        return;
    }
    keep_validators(e, f);
    e->off = 0;
    e->len = in.len;
    e->nstage = 0;
    nf_begin(&e->scan, take_item, e);
    e->phase = NE_PARSE;
}

/* The scan is over: the body goes back to the OS at once, and its stories go into the pool a
 * few a step (NE_COMMIT), the feed's old ones out first. */
static void scanned(ne_t *e, int64_t now_ms)
{
    ne_feed_t *f = &e->feeds[e->cur];
    if (e->net.release) e->net.release(e->net.u);
    if (nf_end(&e->scan) == NF_NOT_FEED) {
        f->etag[0] = f->lastmod[0] = 0;           /* a portal's page: no validator of it */
        failed(e, f, NP_NOT_FEED, 0, now_ms);
        e->phase = NE_IDLE;
        e->last_cat = f->cat;
        e->last_problem = f->problem;
        e->cur = -1;
        e->last_end_ms = now_ms;
        return;
    }
    drop_cat(e, f->cat);
    e->ncommit = 0;
    e->phase = NE_COMMIT;
}

static void commit_step(ne_t *e, int64_t now_ms, int64_t wall)
{
    ne_feed_t *f = &e->feeds[e->cur];
    for (int k = 0; k < NE_COMMIT_STEP && e->ncommit < e->nstage; k++)
        insert(e, f->cat, &e->stage[e->ncommit++]);
    if (e->ncommit < e->nstage) return;
    count_stories(e);
    read_ok(e, f, now_ms, wall);
    e->last_cat = f->cat;
    e->last_problem = f->problem;
    e->phase = NE_IDLE;
    e->cur = -1;
    e->last_end_ms = now_ms;
}

uint32_t ne_step(ne_t *e, int64_t now_ms, int64_t wall, uint32_t budget)
{
    if (e->phase == NE_IDLE) { start(e, now_ms); return 0; }
    if (e->phase == NE_WAIT) { landed(e, now_ms, wall); return 0; }
    if (e->phase == NE_COMMIT) { commit_step(e, now_ms, wall); return 0; }
    static char buf[512];
    uint32_t done = 0;
    while (done < budget) {
        uint32_t want = sizeof buf;
        if (want > budget - done) want = budget - done;
        if (e->off >= e->len) { scanned(e, now_ms); return done; }
        if (want > e->len - e->off) want = e->len - e->off;
        const int32_t n = e->net.read ? e->net.read(e->net.u, e->off, buf, want) : -1;
        if (n <= 0) { scanned(e, now_ms); return done; }   /* the body ends early */
        const size_t used = nf_feed(&e->scan, buf, (size_t)n);
        e->off += (uint32_t)used;
        done += (uint32_t)used;
        if (e->scan.stopped) { scanned(e, now_ms); return done; }
        if (used < (size_t)n) return done;        /* a story was finished: that is this step */
    }
    return done;
}

/* ---- for the screen ------------------------------------------------------------------ */

int ne_failing(const ne_t *e, int *first)
{
    int n = 0;
    for (int i = 0; i < e->nfeeds; i++)
        if (e->feeds[i].problem) {
            if (!n && first) *first = i;
            n++;
        }
    return n;
}

int ne_state(const ne_t *e)
{
    if (!e->pubs || !e->topics) return NE_S_NO_PICKS;
    if (!e->nfeeds) return NE_S_NO_FEED;
    if (e->nstories) return NE_S_STORIES;
    bool waiting = e->phase != NE_IDLE, any_ok = false, all_offline = true, any_fail = false;
    for (int i = 0; i < e->nfeeds; i++) {
        const ne_feed_t *f = &e->feeds[i];
        if (!f->tried) waiting = true;
        if (f->read_ok && !f->problem) any_ok = true;
        if (f->problem) { any_fail = true; if (f->problem != NP_OFFLINE) all_offline = false; }
    }
    if (any_ok) return NE_S_EMPTY;
    if (waiting && !any_fail) return NE_S_FETCHING;
    if (any_fail) return all_offline ? NE_S_OFFLINE : NE_S_FAILED;
    return NE_S_FETCHING;
}
