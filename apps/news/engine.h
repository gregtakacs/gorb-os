/* engine.h: the news app's fetching and its stories (docs/news-app.md §5).
 *
 * One request at a time, by rotation through the owner's picked feeds: the feed most overdue
 * goes next, never sooner than NE_GAP_MS after the last request ended, and each feed is due
 * again one poll interval after it was read. A feed that sent an ETag or a Last-Modified gets
 * them back (If-None-Match / If-Modified-Since), so an unchanged feed answers 304 and is not
 * downloaded again. A failure backs that feed off (5, 10, 20, 40, then 60 minutes, or what
 * the server's Retry-After asks if longer); a feed the orb cannot read as it stands (too big,
 * moved, gone) rests six hours, and says why.
 *
 * The network is reached through ne_net_t, so tools/host_news_test.py drives the whole engine
 * with a fake one; main.c hands it the SDK's orb_net_* calls. Nothing here draws. */
#pragma once
#include <stdbool.h>
#include <stdint.h>

#include "feed.h"

#define NE_POOL        60          /* stories kept, newest first, across every feed */
#define NE_PER_FEED    20          /* the most read from one feed (a scan stops there) */
#define NE_FEEDS_MAX   32
#define NE_GAP_MS      2000u
#define NE_BACKOFF0_MS 300000u     /* 5 min, doubling */
#define NE_BACKOFF_MAX 3600000u    /* to an hour */
#define NE_REST_MS     21600000u   /* six hours: too big, moved, gone */
#define NE_RETRY_MAX_S 86400u
#define NE_ETAG_MAX    96
#define NE_LASTMOD_MAX 40
#define NE_HDRS_MAX    255         /* the SDK's request header cap */

/* The SDK's orb_net_info_t, as much of it as the engine reads. */
enum { NE_NET_IDLE = 0, NE_NET_BUSY = 1, NE_NET_DONE = 2, NE_NET_FAILED = 3 };
#define NE_ERR_INVALID_SIZE 0x104  /* ORB_ERR_INVALID_SIZE: the body passed 256 KB */
typedef struct {
    int32_t  state, status;
    uint32_t len, retry_after_s;
    int32_t  err;
} ne_info_t;

typedef struct {
    void    *u;
    int32_t (*request)(void *u, const char *url, const char *headers);   /* 0 = sent */
    int32_t (*info)(void *u, ne_info_t *out);                            /* 0 = filled */
    int32_t (*read)(void *u, uint32_t off, void *buf, uint32_t cap);     /* bytes read */
    int32_t (*header)(void *u, const char *name, char *buf, uint32_t cap); /* len, -1 absent */
    void    (*release)(void *u);
} ne_net_t;

/* Why a feed was not read, last time it was asked. */
enum {
    NP_NONE, NP_OFFLINE, NP_TOO_BIG, NP_MOVED, NP_GONE, NP_REFUSED, NP_SERVER, NP_NOT_FEED,
    NP_NO_ROOM,
};

typedef struct {
    uint8_t  cat;                  /* index into NEWS_FEEDS */
    uint8_t  problem;              /* NP_* of the last attempt */
    uint8_t  fails;                /* in a row */
    uint8_t  tried;                /* asked at least once in this configuration */
    uint8_t  read_ok;              /* read at least once (a 200 or a 304) */
    uint8_t  stories;              /* in the pool now */
    uint32_t backoff_ms;
    int64_t  next_ms, last_try_ms; /* uptime */
    int64_t  ok_wall;              /* the wall second it was last read, 0 never */
    char     etag[NE_ETAG_MAX];
    char     lastmod[NE_LASTMOD_MAX];
} ne_feed_t;

typedef struct {
    uint8_t  cat;
    uint32_t hash;                 /* of the title's letters: one story in two feeds shows once */
    uint32_t seq;                  /* arrival order, for stories with no date */
    int64_t  when;                 /* unix seconds, 0 unknown */
    char     title[NF_TITLE_MAX];
    char     sum[NF_SUM_MAX];
} ne_story_t;

/* What the screen should say, from the stories and the feeds' states. */
enum { NE_S_NO_PICKS, NE_S_NO_FEED, NE_S_FETCHING, NE_S_OFFLINE, NE_S_FAILED, NE_S_EMPTY, NE_S_STORIES };

enum { NE_IDLE, NE_WAIT, NE_PARSE, NE_COMMIT };
#define NE_FREE        0xFF        /* a pool slot with no story */
#define NE_COMMIT_STEP 2           /* stories put into the pool by one step */
/* Story i of the list (0 the newest). */
#define NE_STORY(e, i) (&(e)->pool[(e)->order[(i)]])

typedef struct {
    ne_net_t   net;
    uint32_t   interval_ms;
    uint32_t   pubs, topics;
    int        nfeeds;
    ne_feed_t  feeds[NE_FEEDS_MAX];
    int        nstories;
    ne_story_t pool[NE_POOL];      /* the stories, in any slot; a free slot's cat is NE_FREE */
    uint8_t    order[NE_POOL];     /* their slots, newest first, undated last in arrival order */
    uint32_t   seq;
    /* the request in flight */
    int        cur;                /* index into feeds, -1 none */
    uint8_t    phase;
    uint32_t   off, len;
    int64_t    last_end_ms;        /* the last request's end, uptime; <0 none yet */
    nf_scan_t  scan;
    int        nstage, ncommit;    /* stories scanned, and how many of them are in the pool */
    nf_item_t  stage[NE_PER_FEED];
    /* for the screen */
    uint32_t   gen;                /* moves whenever anything the screen shows changes */
    int64_t    updated_wall;       /* the last feed read, wall seconds; 0 never */
    uint32_t   requests;           /* sent, for the log and the tests */
    int        last_cat;           /* the last request handled: its feed, -1 none */
    int32_t    last_status;        /* its HTTP status, 0 on a transport failure */
    uint8_t    last_problem;
} ne_t;

void ne_init(ne_t *e, const ne_net_t *net);
/* The owner's picks (bitmasks of the publisher and topic choices) and poll interval. Feeds
 * that stay keep their state and stories; dropped ones lose theirs; new ones are due now. */
void ne_configure(ne_t *e, uint32_t pubs, uint32_t topics, uint32_t interval_min, int64_t now_ms);
/* One step, of bounded work whatever the feed: start a due request, take a landed one, scan
 * up to `budget` bytes of its body (stopping early once a story is finished, so one story's
 * cleaning is the most a step adds), or put NE_COMMIT_STEP of the scanned stories into the
 * pool. main.c calls it again while its own time slice lasts. `wall` is unix seconds (0 when
 * the clock has not synced). Answers the bytes scanned. */
uint32_t ne_step(ne_t *e, int64_t now_ms, int64_t wall, uint32_t budget);
/* Built for one feed: the request's own header lines (Accept, and the validators it has). */
void ne_headers(const ne_feed_t *f, char *out, uint32_t cap);

int  ne_state(const ne_t *e);
int  ne_failing(const ne_t *e, int *first);            /* feeds with a problem; the first's index */
const char *ne_source(int cat);                        /* "BBC" */
const char *ne_feed_url(int cat);
int  ne_feed_topic(int cat);
int  ne_feed_count(void);
