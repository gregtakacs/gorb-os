#!/usr/bin/env python3
"""host_news_test.py: the news app's scanner, words, layout and fetching, on gcc.

    python3 tools/host_news_test.py             # all checks
    python3 tools/host_news_test.py --mutations # and prove a few of them bite

apps/news/{feed,text,engine,layout}.c compile as they stand, with ASan and UBSan, beside a C
driver that checks (docs/news-app.md §8):

  scan      the hand-made fixtures in tests/fixtures/news (RSS 2.0 with CDATA, escaped HTML,
            content:encoded, an image-only description, Atom, RSS 1.0, a captive portal's
            page), each fed whole, a byte at a time and in odd pieces, with the same stories
            out every way
  hostile   nesting a million deep, one item of 300 KB, an unclosed tag, CDATA and comment
            cut off at the end, a '>' inside a quoted attribute, 5000 items (the scan stops at
            NE_PER_FEED), NULs and control bytes, invalid UTF-8, bidi overrides, and random
            bytes: no crash, no read past a buffer, bounded output
  words     UTF-8 folded to ASCII (accents, quotes, dashes, bidi and zero-width dropped,
            invalid bytes dropped), cut on a word with "...", dates (RFC 822 and ISO 8601,
            zones), the age line
  fit       wrapping to per-line widths with "..." on the last line, a word wider than a line
  layout    every line of every screen (3, 5 and 10 on the glass, the card, the messages)
            inside the round glass at its height, with stories of every length
  engine    a fake network: rotation, one request at a time, the gap, ETag and
            If-Modified-Since sent back and a 304 kept, backoff 5-10-20-40-60, Retry-After,
            too big (the OS's 256 KB refusal) / moved / gone resting six hours, a portal page,
            a settings change dropping a feed's stories and its request in flight, the pool's
            order, its cap and its de-duplication, the header room, the screen's states
  faces     faces.h's widths equal LVGL's montserrat sources, where this machine has them
  themes    the shelf's Scope (and any look in apps/news/build/themes): its values are the
            widths the OS measures of its own fonts (main/stage/orb_label.c), and every screen
            fits the glass in them
"""
import glob
import os
import random
import re
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
APP = os.path.join(ROOT, "apps", "news")
FIX = os.path.join(ROOT, "tests", "fixtures", "news")
SRCS = ["feed.c", "text.c", "engine.c", "layout.c"]

DRIVER = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "engine.h"
#include "faces.h"
#include "feed.h"
#include "layout.h"
#include "text.h"
#include "words.h"
#include "orb_label.h"

static int fails, checks;
#define CHECK(cond, ...) do { checks++; if (!(cond)) { fails++; printf("FAIL "); printf(__VA_ARGS__); printf("\n"); } } while (0)

/* ---- scan mode: print what a file yields, fed in pieces of `chunk` ---- */
static bool emit_print(void *ctx, const nf_item_t *it)
{
    int *n = ctx;
    printf("T\t%s\nS\t%s\nW\t%lld\n", it->title, it->sum, (long long)it->when);
    for (const char *p = it->title; *p; p++) if ((unsigned char)*p < 0x20 || (unsigned char)*p > 0x7E) printf("BADBYTE title\n");
    for (const char *p = it->sum; *p; p++) if ((unsigned char)*p < 0x20 || (unsigned char)*p > 0x7E) printf("BADBYTE sum\n");
    return ++*n < 20;
}

static int scan_file(const char *path, size_t chunk)
{
    FILE *f = fopen(path, "rb");
    if (!f) return 2;
    fseek(f, 0, SEEK_END);
    long n = ftell(f);
    fseek(f, 0, SEEK_SET);
    char *b = malloc((size_t)n + 1);
    if (fread(b, 1, (size_t)n, f) != (size_t)n) return 2;
    fclose(f);
    static nf_scan_t s;
    int items = 0;
    nf_begin(&s, emit_print, &items);
    for (long off = 0; off < n && !s.stopped;) {
        size_t k = chunk ? chunk : (size_t)n;
        if ((long)k > n - off) k = (size_t)(n - off);
        off += (long)nf_feed(&s, b + off, k);   /* a finished story hands back the rest */
    }
    printf("V\t%d\n", nf_end(&s));
    free(b);
    return 0;
}

/* ---- a fake network ---- */
typedef struct {
    int busy_polls;            /* info answers BUSY this many times first */
    ne_info_t answer;
    const char *body; uint32_t body_len;
    const char *etag, *lastmod;
    int refuse;                /* request() fails */
    char url[600], hdrs[600];
    int requests, released, in_flight, max_in_flight;
} fake_t;
static int32_t f_request(void *u, const char *url, const char *h)
{
    fake_t *f = u;
    if (f->refuse) return 0x103;
    if (f->in_flight) return 0x103;          /* the SDK refuses a second request */
    snprintf(f->url, sizeof f->url, "%s", url);
    snprintf(f->hdrs, sizeof f->hdrs, "%s", h ? h : "");
    f->requests++; f->in_flight = 1;
    if (f->in_flight > f->max_in_flight) f->max_in_flight = f->in_flight;
    return 0;
}
static int32_t f_info(void *u, ne_info_t *o)
{
    fake_t *f = u;
    if (f->busy_polls > 0) { f->busy_polls--; memset(o, 0, sizeof *o); o->state = NE_NET_BUSY; return 0; }
    *o = f->answer;
    if (o->state == NE_NET_DONE) o->len = f->body_len;
    return 0;
}
static int32_t f_read(void *u, uint32_t off, void *buf, uint32_t cap)
{
    fake_t *f = u;
    if (off >= f->body_len) return 0;
    uint32_t n = f->body_len - off < cap ? f->body_len - off : cap;
    memcpy(buf, f->body + off, n);
    return (int32_t)n;
}
static int32_t f_header(void *u, const char *name, char *buf, uint32_t cap)
{
    fake_t *f = u;
    const char *v = !strcmp(name, "ETag") ? f->etag : !strcmp(name, "Last-Modified") ? f->lastmod : NULL;
    if (!v) return -1;
    snprintf(buf, cap, "%s", v);
    return (int32_t)strlen(v);
}
static void f_release(void *u) { fake_t *f = u; f->released++; f->in_flight = 0; }

static fake_t F;
static ne_t E;
static const ne_net_t NET = { &F, f_request, f_info, f_read, f_header, f_release };

static void answer(int state, int status, int err, uint32_t ra, const char *body)
{
    memset(&F.answer, 0, sizeof F.answer);
    F.answer.state = state; F.answer.status = status; F.answer.err = err; F.answer.retry_after_s = ra;
    F.body = body ? body : ""; F.body_len = (uint32_t)strlen(F.body);
}

/* run the engine until idle again (the request landed and was handled), at time t */
static void run(int64_t t)
{
    for (int i = 0; i < 100000; i++) {
        ne_step(&E, t, 1795833600, 4096);
        if (E.phase == NE_IDLE) return;
    }
}

static char RSS3[4096];
static const char *rss(int n, const char *tag)
{
    int o = snprintf(RSS3, sizeof RSS3, "<rss version=\"2.0\"><channel><title>x</title>");
    for (int i = 0; i < n; i++)
        o += snprintf(RSS3 + o, sizeof RSS3 - (size_t)o,
                      "<item><title>%s story %d</title><description>About %d.</description>"
                      "<pubDate>Sat, 28 Nov 2026 0%d:00:00 GMT</pubDate></item>", tag, i, i, i % 10);
    snprintf(RSS3 + o, sizeof RSS3 - (size_t)o, "</channel></rss>");
    return RSS3;
}

static int cat_of(const char *src, int topic_url_hint) { (void)topic_url_hint; for (int i = 0; i < ne_feed_count(); i++) if (!strcmp(ne_source(i), src)) return i; return -1; }

static void engine_tests(void)
{
    /* the catalogue: https, an origin and a path the SDK takes (orb_app_net.c: 72 and 480) */
    for (int i = 0; i < ne_feed_count(); i++) {
        const char *u = ne_feed_url(i), *p = strchr(u + 8, '/');
        CHECK(!strncmp(u, "https://", 8) && p && p - u < 72 && strlen(p) < 480 && ne_source(i)[0], "catalogue %d: %s", i, u);
        for (int k = 0; k < i; k++) CHECK(strcmp(u, ne_feed_url(k)), "catalogue %d repeats %s", i, u);
    }
    /* picks: BBC (bit 0) and NPR (bit 2), Top stories (bit 0): two feeds */
    memset(&F, 0, sizeof F);
    ne_init(&E, &NET);
    CHECK(ne_state(&E) == NE_S_NO_PICKS, "no picks before configure");
    ne_configure(&E, 0, 1, 15, 0);
    CHECK(ne_state(&E) == NE_S_NO_PICKS, "no publishers picked");
    ne_configure(&E, 1u << 1, 1u << 0, 15, 0);    /* The Guardian's top stories do not fit */
    CHECK(E.nfeeds == 0 && ne_state(&E) == NE_S_NO_FEED, "Guardian top stories: no feed");
    ne_configure(&E, 1u << 0 | 1u << 2, 1u << 0, 15, 0);
    CHECK(E.nfeeds == 2, "two feeds picked, got %d", E.nfeeds);
    CHECK(ne_state(&E) == NE_S_FETCHING, "fetching before the first answer");

    answer(NE_NET_DONE, 200, 0, 0, rss(3, "bbc"));
    F.busy_polls = 3; F.etag = "W/\"abc\""; F.lastmod = "Sat, 28 Nov 2026 02:00:00 GMT";
    run(1000);
    CHECK(F.requests == 1 && strstr(F.url, "bbci.co.uk/news/rss.xml"), "first request is BBC's: %s", F.url);
    CHECK(strstr(F.hdrs, "Accept: application/rss+xml") && !strstr(F.hdrs, "If-None-Match"), "first request: Accept, no validators: %s", F.hdrs);
    CHECK(E.nstories == 3 && ne_state(&E) == NE_S_STORIES, "three stories after BBC, got %d", E.nstories);
    CHECK(F.released == 1, "the body was released");
    CHECK(!strcmp(E.feeds[0].etag, "W/\"abc\"") && E.feeds[0].lastmod[0], "validators kept");
    /* the gap: nothing within NE_GAP_MS */
    answer(NE_NET_DONE, 200, 0, 0, rss(2, "npr"));
    ne_step(&E, 1500, 1795833600, 4096);
    CHECK(F.requests == 1, "no second request inside the gap");
    run(1000 + NE_GAP_MS + 10);
    CHECK(F.requests == 2 && strstr(F.url, "npr.org/1001"), "rotation: NPR next: %s", F.url);
    CHECK(E.nstories == 5, "five stories after NPR, got %d", E.nstories);
    CHECK(F.max_in_flight == 1, "one request at a time");
    /* nothing more until a feed is due */
    for (int64_t t = 4000; t < 15 * 60000; t += 30000) ne_step(&E, t, 1795833600, 4096);
    CHECK(F.requests == 2, "no request before the interval, got %d", F.requests);
    /* due: BBC with its validators; a 304 keeps its stories */
    answer(NE_NET_DONE, 304, 0, 0, NULL);
    run(1000 + 15 * 60000);
    CHECK(F.requests == 3 && strstr(F.url, "bbci"), "BBC again after 15 min");
    CHECK(strstr(F.hdrs, "If-None-Match: W/\"abc\"") && strstr(F.hdrs, "If-Modified-Since: Sat, 28 Nov 2026 02:00:00 GMT"),
          "validators sent back: %s", F.hdrs);
    CHECK(E.nstories == 5 && E.feeds[0].problem == NP_NONE, "304 keeps the stories");
    CHECK(E.feeds[0].next_ms == 1000 + 15 * 60000 + 15 * 60000, "next read one interval on");

    /* backoff: a feed failing at the transport 6 times: 5, 10, 20, 40, 60, 60 min */
    ne_init(&E, &NET); memset(&F, 0, sizeof F);
    ne_configure(&E, 1u << 2, 1u << 0, 15, 0);    /* NPR alone */
    answer(NE_NET_DONE, 200, 0, 0, rss(2, "npr"));
    run(0);
    int64_t t = E.feeds[0].next_ms;
    const uint32_t want[] = { 5, 10, 20, 40, 60, 60 };
    answer(NE_NET_FAILED, 0, 0x107, 0, NULL);
    for (int k = 0; k < 6; k++) {
        run(t);
        CHECK(E.feeds[0].problem == NP_OFFLINE, "offline problem");
        CHECK(E.feeds[0].next_ms - t == (int64_t)want[k] * 60000, "backoff %d: %lld min", k, (long long)((E.feeds[0].next_ms - t) / 60000));
        t = E.feeds[0].next_ms;
    }
    int first = -1;
    CHECK(ne_failing(&E, &first) == 1 && first == 0, "one feed failing");
    CHECK(E.nstories == 2 && ne_state(&E) == NE_S_STORIES, "a failure keeps the feed's last stories");
    /* Retry-After longer than the backoff wins */
    answer(NE_NET_DONE, 429, 0, 7200, "slow down");
    run(t);
    CHECK(E.feeds[0].problem == NP_REFUSED && E.feeds[0].next_ms - t == 7200000, "Retry-After 2 h honoured");
    /* success clears the backoff */
    t = E.feeds[0].next_ms;
    answer(NE_NET_DONE, 200, 0, 0, rss(2, "npr"));
    run(t);
    CHECK(E.feeds[0].problem == NP_NONE && E.feeds[0].backoff_ms == 0 && E.feeds[0].next_ms - t == 15 * 60000, "read again: back to the interval");

    /* rest six hours: too big (the OS refuses past 256 KB), moved, gone; a 503 backs off */
    struct { int st, status, err, p; uint32_t wait; const char *what; } R[] = {
        { NE_NET_FAILED, 200, NE_ERR_INVALID_SIZE, NP_TOO_BIG, NE_REST_MS, "too big" },
        { NE_NET_DONE, 301, 0, NP_MOVED, NE_REST_MS, "moved" },
        { NE_NET_DONE, 410, 0, NP_GONE, NE_REST_MS, "gone" },
        { NE_NET_DONE, 404, 0, NP_GONE, NE_REST_MS, "not found" },
        { NE_NET_DONE, 503, 0, NP_SERVER, NE_BACKOFF0_MS, "server" },
        { NE_NET_DONE, 403, 0, NP_REFUSED, NE_BACKOFF0_MS * 2, "forbidden" },
    };
    for (int k = 0; k < 6; k++) {
        t = E.feeds[0].next_ms;
        answer(R[k].st, R[k].status, R[k].err, 0, "x");
        run(t);
        const ne_feed_t *f = &E.feeds[0];
        CHECK(f->problem == R[k].p, "%s: problem %d", R[k].what, f->problem);
        CHECK(f->next_ms - t == (int64_t)R[k].wait, "%s waits %lld min", R[k].what, (long long)((f->next_ms - t) / 60000));
    }

    /* a captive portal's page: not a feed, the old stories stay, no validator kept */
    ne_init(&E, &NET); memset(&F, 0, sizeof F);
    ne_configure(&E, 1u << 0, 1u << 0, 15, 0);
    F.etag = "\"portal\"";
    answer(NE_NET_DONE, 200, 0, 0, "<!DOCTYPE html><html><body><item><title>x</title></item></body></html>");
    run(0);
    CHECK(E.feeds[0].problem == NP_NOT_FEED && !E.feeds[0].etag[0] && E.nstories == 0, "portal page: not a feed");
    CHECK(ne_state(&E) == NE_S_FAILED, "state failed, got %d", ne_state(&E));
    ne_init(&E, &NET); memset(&F, 0, sizeof F);
    ne_configure(&E, 1u << 0, 1u << 0, 15, 0);
    answer(NE_NET_FAILED, 0, 0x107, 0, NULL);
    run(0);
    CHECK(ne_state(&E) == NE_S_OFFLINE, "all offline: state offline");
    answer(NE_NET_DONE, 200, 0, 0, "<rss><channel></channel></rss>");
    run(E.feeds[0].next_ms);
    CHECK(ne_state(&E) == NE_S_EMPTY, "a feed with no items: empty");
    F.refuse = 1;
    run(E.feeds[0].next_ms);
    CHECK(E.feeds[0].problem == NP_NO_ROOM && E.feeds[0].next_ms - E.feeds[0].last_try_ms == 60000, "a refused request waits a minute");

    /* settings: a dropped feed loses its stories, and its request in flight */
    ne_init(&E, &NET); memset(&F, 0, sizeof F);
    ne_configure(&E, 1u << 0 | 1u << 2, 1u << 0, 15, 0);
    answer(NE_NET_DONE, 200, 0, 0, rss(4, "bbc")); run(0);
    answer(NE_NET_DONE, 200, 0, 0, rss(4, "npr")); F.busy_polls = 1000;
    ne_step(&E, NE_GAP_MS + 1, 1, 1024);          /* NPR sent */
    for (int i = 0; i < 3; i++) ne_step(&E, NE_GAP_MS + 2, 1, 1024);
    CHECK(E.phase == NE_WAIT, "NPR in flight");
    ne_configure(&E, 1u << 0, 1u << 0, 15, NE_GAP_MS + 3);
    CHECK(E.phase == NE_IDLE && F.in_flight == 0 && E.nfeeds == 1 && E.nstories == 4, "dropping NPR aborts its request, BBC's 4 stay");
    ne_configure(&E, 1u << 2, 1u << 0, 15, NE_GAP_MS + 4);
    CHECK(E.nstories == 0 && E.nfeeds == 1 && E.feeds[0].next_ms == NE_GAP_MS + 4, "BBC dropped: its stories go; NPR due now");
    /* interval: a shorter one brings a read feed forward */
    ne_init(&E, &NET); memset(&F, 0, sizeof F);
    ne_configure(&E, 1u << 0, 1u << 0, 60, 0);
    answer(NE_NET_DONE, 200, 0, 0, rss(1, "bbc")); run(0);
    CHECK(E.feeds[0].next_ms == 60 * 60000, "60 min interval");
    ne_configure(&E, 1u << 0, 1u << 0, 10, 5);
    CHECK(E.feeds[0].next_ms == 10 * 60000, "10 min interval brings it forward");
    ne_configure(&E, 1u << 0, 1u << 0, 1, 5);
    CHECK(E.interval_ms == 10 * 60000, "the interval never under 10 min");

    /* the pool: newest first, undated last, de-duplicated, capped */
    ne_init(&E, &NET); memset(&F, 0, sizeof F);
    ne_configure(&E, 1u << 0 | 1u << 2, 1u << 0, 15, 0);
    answer(NE_NET_DONE, 200, 0, 0,
           "<rss><channel><item><title>Old</title><pubDate>Fri, 27 Nov 2026 01:00:00 GMT</pubDate></item>"
           "<item><title>No date</title></item>"
           "<item><title>New</title><pubDate>Sat, 28 Nov 2026 01:00:00 GMT</pubDate></item>"
           "<item><title>Shared story!</title><pubDate>Sat, 28 Nov 2026 00:00:00 GMT</pubDate></item></channel></rss>");
    run(0);
    CHECK(E.nstories == 4 && !strcmp(NE_STORY(&E, 0)->title, "New") && !strcmp(NE_STORY(&E, 3)->title, "No date"), "newest first, undated last");
    answer(NE_NET_DONE, 200, 0, 0, "<rss><channel><item><title>shared  STORY</title></item></channel></rss>");
    run(NE_GAP_MS + 1);
    CHECK(E.nstories == 4, "the same story from a second feed shows once");
    /* 30 + 30 + 30 stories from three feeds: the pool keeps the newest NE_POOL */
    ne_init(&E, &NET); memset(&F, 0, sizeof F);
    ne_configure(&E, 1u << 0 | 1u << 2 | 1u << 3, 1u << 0, 15, 0);
    static char big[64 * 1024];
    for (int fd = 0; fd < 3; fd++) {
        int o = snprintf(big, sizeof big, "<rss><channel>");
        for (int i = 0; i < 30; i++)
            o += snprintf(big + o, sizeof big - (size_t)o, "<item><title>f%d s%d</title><pubDate>2026-11-%02dT%02d:00:00Z</pubDate></item>", fd, i, 1 + i, fd * 3);
        snprintf(big + o, sizeof big - (size_t)o, "</channel></rss>");
        answer(NE_NET_DONE, 200, 0, 0, big);
        run(fd * (NE_GAP_MS + 1));
    }
    CHECK(E.nstories <= NE_POOL, "the pool is capped: %d", E.nstories);
    bool ordered = true;
    for (int i = 1; i < E.nstories; i++) if (NE_STORY(&E, i)->when > NE_STORY(&E, i - 1)->when) ordered = false;
    CHECK(ordered, "the pool stays newest first");
    int per = 0;
    for (int i = 0; i < E.nstories; i++) if (NE_STORY(&E, i)->cat == E.feeds[0].cat) per++;
    CHECK(per <= NE_PER_FEED, "a feed gives at most NE_PER_FEED: %d", per);
    CHECK(E.off < F.body_len, "the scan stopped at NE_PER_FEED stories, before the body's end (%u of %u)", E.off, F.body_len);
    /* the budget: a step scans no more than it was given */
    ne_init(&E, &NET); memset(&F, 0, sizeof F);
    ne_configure(&E, 1u << 0, 1u << 0, 15, 0);
    answer(NE_NET_DONE, 200, 0, 0, big);
    ne_step(&E, 0, 1, 512); ne_step(&E, 0, 1, 512);
    uint32_t most = 0;
    while (E.phase != NE_IDLE) { uint32_t n = ne_step(&E, 0, 1, 700); if (n > most) most = n; }
    CHECK(most <= 700, "a step's scan stays in its budget: %u", most);

    /* the header room: a long ETag is not kept; one with a line break never sent */
    ne_feed_t fd;
    memset(&fd, 0, sizeof fd);
    memset(fd.etag, 'e', NE_ETAG_MAX - 1); fd.etag[NE_ETAG_MAX - 1] = 0;
    snprintf(fd.lastmod, sizeof fd.lastmod, "Sat, 28 Nov 2026 02:00:00 GMT");
    char h[NE_HDRS_MAX + 1];
    ne_headers(&fd, h, sizeof h);
    CHECK(strlen(h) <= NE_HDRS_MAX && strstr(h, "If-None-Match") && strstr(h, "If-Modified-Since"), "the longest validators fit 255: %zu", strlen(h));
    ne_init(&E, &NET); memset(&F, 0, sizeof F);
    ne_configure(&E, 1u << 0, 1u << 0, 15, 0);
    static char longtag[200];
    memset(longtag, 'x', 150); longtag[150] = 0;
    F.etag = longtag; F.lastmod = "a\r\nX-Evil: 1";
    answer(NE_NET_DONE, 200, 0, 0, rss(1, "x")); run(0);
    CHECK(!E.feeds[0].etag[0] && !E.feeds[0].lastmod[0], "too long and CRLF validators dropped");
    (void)cat_of;
}

/* ---- words, dates, fitting ---- */
static void fold_is(const char *in, const char *want)
{
    char out[256];
    nt_fold(out, sizeof out, in);
    CHECK(!strcmp(out, want), "fold [%s] -> [%s], want [%s]", in, out, want);
}

static const nt_face_t F18 = { NF_ADV_18, NF_LH_18 }, F14 = { NF_ADV_14, NF_LH_14 }, F28 = { NF_ADV_28, NF_LH_28 };

static void word_tests(void)
{
    fold_is("Caf\xc3\xa9 \xc5\x81\xc3\xb3" "d\xc5\xba", "Cafe Lodz");
    fold_is("\xe2\x80\x9cQuote\xe2\x80\x9d \xe2\x80\x93 dash\xe2\x80\xa6", "\"Quote\" - dash...");
    fold_is("\xc5\x93uvre \xc4\xb2s \xc3\x9f \xc5\xbf", "oeuvre IJs ss s");
    fold_is("ab\xe2\x80\xae" "cd\xe2\x80\xac" "ef\xe2\x81\xa6gh\xe2\x80\x8b" "i", "abcdefghi");
    fold_is("a\x01" "b\x1f" "c\x7f" "d\xc2\x85" "e", "abcde");
    fold_is("  lots \t\n of   space  ", "lots of space");
    fold_is("bad \xc3\x28 \xa0\xa1 \xed\xa0\x80 \xc0\xaf \xf5\x80\x80\x80 end", "bad ( end");
    fold_is("cut \xe2\x82", "cut");
    fold_is("\xd0\x9f\xd1\x80\xd0\xb8", "???");
    fold_is("emoji \xf0\x9f\x98\x80 gone", "emoji gone");
    fold_is("e\xcc\x81" "cole", "ecole");
    fold_is("soft\xc2\xadhyphen nb\xc2\xa0sp", "softhyphen nb sp");
    fold_is("\xc2\xa3" "5 \xe2\x82\xac" "3 50\xc2\xb0", "GBP5 EUR3 50deg");
    char o[16];
    CHECK(nt_fold(o, sizeof o, "a long sentence that will not fit") && strlen(o) < 16, "fold reports a cut");
    nt_fold_cut(o, sizeof o, "a long sentence that will not fit");
    CHECK(!strcmp(o, "a long...") , "fold_cut ends on a word: [%s]", o);
    /* every folded byte is printable ASCII, for any two-byte and three-byte sequence */
    for (uint32_t cp = 0x80; cp < 0x10000; cp++) {
        char u[5] = {0}, out[32];
        if (!nt_utf8(cp, u)) continue;
        nt_fold(out, sizeof out, u);
        for (char *p = out; *p; p++) if (*p < 0x20 || *p > 0x7E) { CHECK(0, "U+%04X folds to a byte %02x", cp, (unsigned char)*p); break; }
    }

    /* entities and HTML */
    char h[256];
    snprintf(h, sizeof h, "<p>One&nbsp;&amp; two &lt;three&gt; &#8216;q&#x2019; &#0; &#xD800; &bogus; R&D</p><br/>end");
    nf_clean_html(h);
    char f[256]; nt_fold(f, sizeof f, h);
    CHECK(!strcmp(f, "One & two <three> 'q' &bogus; R&D end"), "html cleaned: [%s]", f);
    snprintf(h, sizeof h, "a < b and c <d");
    nf_clean_html(h); nt_fold(f, sizeof f, h);
    CHECK(!strcmp(f, "a < b and c"), "a bare < is text, a cut tag is markup: [%s]", f);

    /* dates */
    struct { const char *s; long long t; } D[] = {
        { "Sat, 28 Nov 2026 02:40:17 GMT", 1795833617LL },
        { "Sat, 28 Nov 2026 02:40:17 +0000", 1795833617LL },
        { "Fri, 27 Nov 2026 21:40:17 EST", 1795833617LL },
        { "Sat, 28 Nov 2026 03:40:17 +0100", 1795833617LL },
        { "28 Nov 2026 02:40 GMT", 1795833600LL },
        { "2026-11-28T02:40:17Z", 1795833617LL },
        { "2026-11-28T03:40:17.123+01:00", 1795833617LL },
        { "2026-11-27T21:40:17-0500", 1795833617LL },
        { "2026-11-28", 1795824000LL },
        { "", 0 }, { "yesterday", 0 }, { "Sat, 99 Nov 2026 02:40:17 GMT", 0 }, { "2026-13-01T00:00:00Z", 0 },
    };
    for (size_t i = 0; i < sizeof D / sizeof D[0]; i++)
        CHECK(nf_date(D[i].s) == D[i].t, "date [%s] -> %lld, want %lld", D[i].s, (long long)nf_date(D[i].s), D[i].t);

    char a[32];
    nt_age(a, sizeof a, 1000, 990);   CHECK(!strcmp(a, "just now"), "age now: %s", a);
    nt_age(a, sizeof a, 4000, 1000);  CHECK(!strcmp(a, "50 min ago"), "age min: %s", a);
    nt_age(a, sizeof a, 80000, 1000); CHECK(!strcmp(a, "21 h ago"), "age h: %s", a);
    nt_age(a, sizeof a, 900000, 1000); CHECK(!strcmp(a, "10 d ago"), "age d: %s", a);
    nt_age(a, sizeof a, 1000, 0);     CHECK(!a[0], "no date: no age");
    nt_age(a, sizeof a, 0, 1000);     CHECK(!a[0], "no clock: no age");
    nt_age(a, sizeof a, 1000, 5000);  CHECK(!a[0], "from the future: no age");

    /* fitting */
    int16_t mw[3] = { 120, 120, 120 };
    char out[256];
    int n = nt_wrap(&F18, "Harbour bridge reopens after a week of repairs to its joints", mw, 3, out, sizeof out);
    CHECK(n == 3, "three lines used: %d [%s]", n, out);
    for (char *l = out; l;) {
        char *nl = strchr(l, '\n');
        size_t len = nl ? (size_t)(nl - l) : strlen(l);
        CHECK(nt_w(&F18, l, len) <= 120, "line [%.*s] fits 120: %d", (int)len, l, nt_w(&F18, l, len));
        l = nl ? nl + 1 : NULL;
    }
    CHECK(strstr(out, "...") && out[strlen(out) - 1] == '.', "the last line ends ...: [%s]", out);
    n = nt_wrap(&F18, "Short", mw, 3, out, sizeof out);
    CHECK(n == 1 && !strcmp(out, "Short"), "a short line stands: [%s]", out);
    n = nt_wrap(&F18, "Supercalifragilisticexpialidocious", mw, 2, out, sizeof out);
    CHECK(n == 2 && strchr(out, '\n'), "a long word is broken: [%s]", out);
    n = nt_wrap(&F18, "", mw, 3, out, sizeof out);
    CHECK(n == 0 && !out[0], "nothing: no lines");
    int16_t tiny[1] = { 4 };
    n = nt_wrap(&F18, "Wide", tiny, 1, out, sizeof out);
    CHECK(strlen(out) <= 3 || nt_w(&F18, out, strlen(out)) <= 4 + 15, "a line too narrow for anything: [%s]", out);
    CHECK(nt_chord(233, 233, 0) == 466 && nt_chord(0, 233, 0) == 0 && nt_chord(500, 233, 0) == 0, "chord");
    (void)F28; (void)F14;
}

/* ---- layout ---- */
static nl_faces_t FACES;
static void check_screen(const nl_screen_t *s, const char *what)
{
    for (int i = 0; i < NL_N; i++) {
        const nl_block_t *b = &s->b[i];
        if (!b->lines) continue;
        const nt_face_t *f = &FACES.f[b->face];
        const char *t = i == NL_CBODY ? s->body : b->text;
        int k = 0;
        for (const char *l = t; l; k++) {
            const char *nl = strchr(l, '\n');
            size_t len = nl ? (size_t)(nl - l) : strlen(l);
            const int y = b->y + k * f->lh, w = nt_w(f, l, len);
            int row = y + f->lh <= 233 ? y : y >= 233 ? y + f->lh : 233;
            const int ch = nt_chord(row, 233, 0);
            CHECK(w <= ch - 2 * NL_EDGE + 1 && w <= nl_block_maxw(i), "%s block %d line %d [%.*s] w %d at y %d, chord %d", what, i, k, (int)len, l, w, y, ch);
            CHECK(y >= 8 && y + f->lh <= 466 - 8, "%s block %d line %d inside the glass (y %d)", what, i, k, y);
            l = nl ? nl + 1 : NULL;
        }
        CHECK(k == b->lines, "%s block %d: %d lines, says %d", what, i, k, b->lines);
    }
}

static void layout_tests(const nl_faces_t *fc)
{
    FACES = *fc;
    ne_init(&E, NULL);
    ne_configure(&E, 0x3F, 0x7F, 15, 0);
    const char *T[] = { "A", "Short headline", "A headline of a usual length for a news site today",
        "An extremely long headline that goes on and on, far past what three lines on a small round glass could ever hold without a cut",
        "WWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWW" };
    for (int i = 0; i < NE_POOL; i++) {
        E.order[i] = (uint8_t)i;
        ne_story_t *s = &E.pool[i];
        memset(s, 0, sizeof *s);
        s->cat = (uint8_t)(i % ne_feed_count());
        s->when = 1795833600 - i * 700;
        snprintf(s->title, sizeof s->title, "%s", T[i % 5]);
        for (int k = 0; k < (i * 37) % (NF_SUM_MAX - 1); k++) s->sum[k] = (char)(k % 7 == 6 ? ' ' : 'a' + (k * i) % 26);
    }
    E.nstories = NE_POOL;
    static nl_screen_t S;
    for (int L = 0; L < 3; L++)
        for (int sel = 0; sel < NE_POOL; sel++) {
            int top = nl_top(sel, 0, NE_POOL, L);
            CHECK(sel >= top && sel < top + NL_LADDER[L].per, "selection shown");
            nl_list(&S, &FACES, &E, sel, top, L, 1795833600, "Updated 14:05, 3 feeds not read", NL_T_WARNING);
            check_screen(&S, "list");
            CHECK(S.mark_y >= 0, "the selection is marked");
            int last = -1;
            for (int k = 0; k < NL_SHOWN_MAX; k++) if (S.b[NL_META0 + k].lines) last = k;
            CHECK(last == NL_LADDER[L].per - 1, "ladder %d: %d stories shown", L, last + 1);
            const nl_block_t *m = &S.b[NL_META0 + last];
            CHECK(m->y + FACES.f[NL_F_META].lh <= NL_LIST_BOTTOM, "ladder %d: the list ends above the footer (%d)", L, m->y + FACES.f[NL_F_META].lh);
            nl_card(&S, &FACES, &E, sel, 1795833600);
            check_screen(&S, "card");
            CHECK(!S.body[0] || S.b[NL_CBODY].y + S.b[NL_CBODY].lines * FACES.f[NL_F_BODY].lh <= NL_CARD_BOTTOM, "the card's body ends above its count");
            CHECK(S.b[NL_CBODY].lines <= NL_BODY_LINES && S.b[NL_CHEAD].lines <= 4, "the card's blocks fit their theme boxes");
        }
    nl_message(&S, &FACES, W_WHY_OFFLINE, W_WHY_OFFLINE_2, NL_T_WARNING);
    check_screen(&S, "message");
    CHECK(S.b[NL_MSG1].lines && S.b[NL_MSG2].lines, "both message lines shown");
    CHECK(nl_top(0, 5, 60, 0) == 0 && nl_top(10, 0, 60, 0) == 8 && nl_top(59, 0, 60, 2) == 50 && nl_top(2, 0, 2, 1) == 0, "nl_top");
}

/* measure mode: the OS's own advances (orb_label.c orb_font_measure) for fonts read from a file
 * of records: w, h, n, space, track (u16 each), then n cells of w*h coverage bytes */
static int measure_file(const char *path)
{
    FILE *f = fopen(path, "rb");
    if (!f) return 2;
    uint16_t hd[5];
    while (fread(hd, 2, 5, f) == 5) {
        static orb_font_t ft;
        memset(&ft, 0, sizeof ft);
        const size_t sz = (size_t)hd[0] * hd[1] * hd[2];
        uint8_t *g = malloc(sz);
        if (fread(g, 1, sz, f) != sz) return 2;
        ft.glyphs = g; ft.w = hd[0]; ft.h = hd[1]; ft.n = hd[2]; ft.bpp = 1; ft.space = (uint8_t)hd[3]; ft.track = (uint8_t)hd[4];
        orb_font_measure(&ft);
        printf("%d", ft.h);
        for (int i = 0; i < 95; i++) printf(" %d", ft.adv[i]);
        printf("\n");
        free(g);
    }
    fclose(f);
    return 0;
}

/* layout mode: every screen, in a theme's faces (its values, layout 1, or layout 2 with the
 * masthead's own word after them) */
static int layout_values(const char *path)
{
    static uint8_t v[700];
    static char mast[NL_MAST_MAX + 1];
    FILE *f = fopen(path, "rb");
    if (!f) return 2;
    const size_t n = fread(v, 1, sizeof v, f);
    fclose(f);
    const size_t v1 = 2 + 6 * 96;
    const bool two = n > v1 && v[v1] >= 1 && v[v1] <= NL_MAST_MAX && n == v1 + 1 + v[v1];
    if ((n != v1 && !two) || v[1] != NL_F_N) { printf("FAIL values of %zu B, %d faces\n", n, v[1]); return 1; }
    nl_faces_t fc = { .title = NULL };
    for (int k = 0; k < NL_F_N; k++) fc.f[k] = (nt_face_t){ v + 2 + 96 * k + 1, v[2 + 96 * k] };
    if (two) { memcpy(mast, v + v1 + 1, v[v1]); mast[v[v1]] = 0; fc.title = mast; }
    layout_tests(&fc);
    printf("%d checks, %d failed\n", checks, fails);
    return fails != 0;
}

int main(int argc, char **argv)
{
    if (argc == 4 && !strcmp(argv[1], "scan")) return scan_file(argv[2], (size_t)atoi(argv[3]));
    if (argc == 3 && !strcmp(argv[1], "measure")) return measure_file(argv[2]);
    if (argc == 3 && !strcmp(argv[1], "layout")) return layout_values(argv[2]);
    word_tests();
    nl_faces_t sys_faces = { .title = NULL };
    sys_faces.f[NL_F_TITLE] = F28; sys_faces.f[NL_F_HEAD] = F18; sys_faces.f[NL_F_HEAD_S] = F14;
    sys_faces.f[NL_F_META] = F14; sys_faces.f[NL_F_BODY] = F18; sys_faces.f[NL_F_FOOT] = F14;
    layout_tests(&sys_faces);
    engine_tests();
    printf("%d checks, %d failed\n", checks, fails);
    return fails != 0;
}
"""

FIXTURES = {
    "rss-cdata.xml": [
        ("Harbour bridge reopens after week of repairs", "Engineers say the crossing is safe again after cracks were found in a joint.", 1795828200),
        ("Council votes to keep the night buses", "The service had been due to end in March.", 1795817865),
        ("Tom & Jerry's \"best\" ]] a]>b moments", "A look back, with clips.", 1795804925),
    ],
    "rss-html.xml": [
        ("Mad about dance: a movement that started in a garage",
         "What started as one artist's answer to a long lockdown is now a nationwide craze. Continue reading...", 1795759256),
        ("Cafe owners in Zurich - and Lodz - fight rent rises", "Prices rose 12% \"in a year\", owners say ...", 1795734900),
    ],
    "rss-content.xml": [
        ("Astronaut Visits the Assembly Building",
         "An astronaut stands inside an engine test article during a visit on Tuesday. The engines will power the core stage [...]", 1795791660),
        ("Probe Sends First Pictures", "Only a body.", 1795703400),
    ],
    "rss-img.xml": [("Top court upholds the law on signs", "", 1795776500)],
    "atom.xml": [("Rockets & rovers", "Two launches this week.", 1795825800),
                 ("Only content here", "Words in xhtml.", 1795791600)],
    "rdf.xml": [("An RSS 1.0 story", "Plain text (c) 2026 - fine.", 1795608000)],
    "portal.html": None,
}


def parse(out):
    items, verdict, bad = [], None, False
    cur = {}
    for line in out.splitlines():
        if line.startswith("BADBYTE"):
            bad = True
            continue
        k, _, v = line.partition("\t")
        if k == "T":
            cur = {"t": v}
        elif k == "S":
            cur["s"] = v
        elif k == "W":
            items.append((cur["t"], cur["s"], int(v)))
        elif k == "V":
            verdict = int(v)
    return items, verdict, bad


def build(tmp, extra=""):
    drv = os.path.join(tmp, "drv.c")
    open(drv, "w").write(DRIVER)
    exe = os.path.join(tmp, "news_host")
    srcs = []
    for s in SRCS:
        src = open(os.path.join(APP, s)).read()
        if extra and s in extra:
            for a, b in extra[s]:
                if a not in src:
                    sys.exit("mutation anchor missing in %s: %s" % (s, a))
                src = src.replace(a, b, 1)
        p = os.path.join(tmp, s)
        open(p, "w").write(src)
        srcs.append(p)
    cmd = ["gcc", "-std=gnu11", "-O1", "-g", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
           "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-I", APP,
           "-I", os.path.join(ROOT, "main", "stage"), "-I", os.path.join(ROOT, "main", "art"),
           "-o", exe, drv] + srcs + [os.path.join(ROOT, "main", "stage", "orb_label.c"), "-lm"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        print("COMPILE FAILED\n" + r.stderr[-4000:])
        return None
    return exe


def run_scan(exe, path, chunk):
    r = subprocess.run([exe, "scan", path, str(chunk)], capture_output=True, text=True, timeout=300,
                       env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"))
    return r.returncode, r.stdout, r.stderr


def hostile_files(tmp):
    """Feeds made to break a scanner, and what each must give."""
    out = {}
    def w(name, data):
        p = os.path.join(tmp, name)
        open(p, "wb").write(data)
        out[name] = p
    w("deep.xml", b"<rss><channel><item><title>Deep</title>" + b"<a>" * 1000000 + b"x" + b"</a>" * 1000000 + b"</item></channel></rss>")
    w("huge-item.xml", b"<rss><channel><item><title>Huge</title><description>" + b"word " * 60000 +
      b"</description></item><item><title>After</title></item></channel></rss>")
    w("unclosed-tag.xml", b"<rss><channel><item><title>Fine</title></item><item><title>Cut <b")
    w("unclosed-cdata.xml", b"<rss><channel><item><title>Fine</title></item><item><title><![CDATA[never ends")
    w("unclosed-comment.xml", b"<rss><channel><item><title>Fine</title></item><!-- never ends <item><title>No</title></item>")
    w("quoted-gt.xml", b"<rss><channel><item><title a=\"x>y\" b='>'>Quoted</title></item></channel></rss>")
    w("many.xml", b"<rss><channel>" + b"<item><title>n</title></item>" * 5000 + b"</channel></rss>")
    w("nul.xml", b"<rss><channel><item><title>Nul\x00byte\x01\x02 and \x1b[31mred</title></item></channel></rss>")
    w("bidi.xml", "<rss><channel><item><title>evil\u202egnp.exe \u2066x\u2069 \u200bz</title></item></channel></rss>".encode())
    w("badutf8.xml", b"<rss><channel><item><title>bad \xff\xfe \xc3 \xe2\x82 ok</title></item></channel></rss>")
    w("bigname.xml", b"<rss><channel><item><" + b"t" * 5000 + b">x</" + b"t" * 5000 + b"><title>Named</title></item></channel></rss>")
    w("entities.xml", b"<rss><channel><item><title>&#99999999999; &#x110000; &" + b"a" * 400 + b"; &amp</title></item></channel></rss>")
    w("nested-item.xml", b"<rss><channel><item><title>Outer</title><item><title>Inner</title></item></item></channel></rss>")
    w("empty.xml", b"")
    w("html.html", b"<html><body>404</body></html>")
    rnd = random.Random(1)
    for k in range(6):
        alphabet = b"<>/!?[]-&;#x\"'= abcitlemCDATA\x00\xc3\xa9\xe2\x80\xae\n"
        w("fuzz%d.xml" % k, b"<rss><channel><item><title>" + bytes(rnd.choice(alphabet) for _ in range(200000)))
    expect = {
        "deep.xml": [("Deep", "", 0)], "huge-item.xml": None, "unclosed-tag.xml": [("Fine", "", 0)],
        "unclosed-cdata.xml": [("Fine", "", 0)], "unclosed-comment.xml": [("Fine", "", 0)],
        "quoted-gt.xml": [("Quoted", "", 0)], "many.xml": None, "nul.xml": [("Nulbyte and [31mred", "", 0)],
        "bidi.xml": [("evilgnp.exe x z", "", 0)], "badutf8.xml": [("bad ok", "", 0)],
        "bigname.xml": [("Named", "", 0)], "entities.xml": None, "nested-item.xml": [("Outer", "", 0)],
        "empty.xml": [], "html.html": [],
    }
    return out, expect


SHELF_THEME = os.path.join(ROOT, "tools", "orb-manager", "themes", "news-scope.orbtheme")
# layout.h's six faces (TITLE, HEAD, HEAD_S, META, BODY, FOOT), as a theme's labels name their
# fonts: (the label slot, the tone whose font it is: 0 normal, 1 accent, 2 warning, 3 quiet)
FACE_LABELS = ((20, 0), (0, 0), (0, 2), (10, 0), (24, 0), (21, 0))
CARRY0, CARRY_N, MAST_MAX = 31, 4, 24


def theme_fonts(els, ts):
    """The font slot each of layout.h's faces is in a theme, read off its labels, and why not."""
    labs = {int(e["slot"]): int(e["str"]) for e in els if int(e["class"]) == ts.CLASS_AUX and int(e["kind"]) == 2}
    out = []
    for slot, tone in FACE_LABELS:
        if slot not in labs:
            return None, "no label %d" % slot
        out.append((labs[slot] >> (4 * tone)) & 15)
    carry = [labs.get(CARRY0 + k) for k in range(CARRY_N)]
    if any(c is not None for c in carry):
        if any(c is None for c in carry):
            return None, "some of the summary's own labels %d..%d, not all" % (CARRY0, CARRY0 + CARRY_N - 1)
        if any(c & 15 != out[4] for c in carry):
            return None, "a summary label not in the summary's font"
    return out, None


def check_theme(exe, tmp, path):
    """A news theme (the shelf's Scope, and any look baked into apps/news/build/themes): its values
    are layout 1, 578 B (or layout 2, the masthead's own word after them), and each face's widths
    are exactly what the OS measures of the font its labels name (main/stage/orb_label.c, compiled
    into the driver); every screen fits the glass in its faces."""
    sys.path.insert(0, HERE)
    import orbbundle as ob
    import theme_schema as ts
    _h, secs = ob.read_bundle(path)
    sec = secs[0]
    els, spr, art = sec["blob"]["elements"], sec["blob"]["sprites"], sec["art"]
    vals = [e for e in els if int(e["class"]) == 11]
    if len(vals) != 1 or int(vals[0]["src"]) not in (1, 2):
        print("FAIL %s: no values of layout 1 or 2" % os.path.basename(path))
        return 1
    sp = spr[int(vals[0]["frame0"])]
    v = bytes(art[sp["off"]:sp["off"] + sp["size"]])
    if int(vals[0]["src"]) == 2:
        n = v[578] if len(v) > 578 else 0
        if not (1 <= n <= MAST_MAX and len(v) == 579 + n and all(0x20 <= c <= 0x7E for c in v[579:])):
            print("FAIL %s: layout 2's masthead is not 1..%d bytes of printable ASCII" % (os.path.basename(path), MAST_MAX))
            return 1
    slots, why = theme_fonts(els, ts)
    if why:
        print("FAIL %s: %s" % (os.path.basename(path), why))
        return 1
    fonts = {int(e["slot"]): e for e in els if int(e["class"]) == ts.CLASS_TEXT}
    rec = b""
    for slot in slots:
        e = fonts[slot]
        g0 = spr[int(e["frame0"])]
        w, h, n = int(e["w"]), int(e["h"]), int(e["n_frames"])
        rec += struct.pack("<5H", w, h, n, int(e["pivot_x"]), int(e["pivot_y"])) + bytes(art[g0["off"]:g0["off"] + w * h * n])
    mf, vf = os.path.join(tmp, "fonts.bin"), os.path.join(tmp, "values.bin")
    open(mf, "wb").write(rec)
    open(vf, "wb").write(v)
    r = subprocess.run([exe, "measure", mf], capture_output=True, text=True, env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"))
    bad = 0
    lines = r.stdout.split("\n")
    for k, slot in enumerate(slots):
        got = [int(x) for x in lines[k].split()]
        want = [v[2 + 96 * k]] + list(v[2 + 96 * k + 1:2 + 96 * (k + 1)])
        if got != want:
            print("FAIL %s: face %d's values differ from the OS's measure of font %d" % (os.path.basename(path), k, slot))
            bad += 1
    r = subprocess.run([exe, "layout", vf], capture_output=True, text=True, env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"))
    for line in r.stdout.splitlines():
        if line.startswith("FAIL"):
            print(line)
    if r.returncode:
        bad += 1
    print("%s   theme %s: values = the OS's measure, %s" % ("ok " if not bad else "FAIL", os.path.basename(path),
                                                           (r.stdout.strip().splitlines() or ["?"])[-1]))
    return bad


def check_faces():
    """faces.h against LVGL's montserrat sources, when the tree has them (managed_components)."""
    import math
    faces = open(os.path.join(APP, "faces.h")).read()
    roots = [ROOT, os.path.join(ROOT, os.pardir, os.pardir, "Projects", "gorb-os"), "/home/greg/docker/Projects/gorb-os"]
    found = 0
    fails = 0
    for px in (14, 18, 28):
        src = None
        for r in roots:
            p = os.path.join(r, "managed_components", "lvgl__lvgl", "src", "font", "lv_font_montserrat_%d.c" % px)
            if os.path.exists(p):
                src = open(p).read()
                break
        if not src:
            continue
        found += 1
        dsc = src[src.index("glyph_dsc[]"):]
        adv = [math.ceil(int(a) / 16) for a in re.findall(r"\.adv_w = (\d+)", dsc)[1:96]]
        tab = [int(x) for x in re.search(r"NF_ADV_%d\[95\] = \{([^}]*)\}" % px, faces).group(1).replace("\n", " ").split(",") if x.strip()]
        lh = int(re.search(r"\.line_height = (\d+)", src).group(1))
        mine = int(re.search(r"#define NF_LH_%d (\d+)" % px, faces).group(1))
        if tab != adv or lh != mine:
            print("FAIL faces.h NF_ADV_%d / NF_LH_%d differ from LVGL's" % (px, px))
            fails += 1
    if not found:
        print("SKIP faces: no LVGL sources on this machine")
    else:
        print("ok   faces: %d of 3 held to LVGL" % found)
    return fails


def main():
    mutations = "--mutations" in sys.argv
    fails = 0
    with tempfile.TemporaryDirectory(prefix="news-host.") as tmp:
        exe = build(tmp)
        if not exe:
            return 1
        r = subprocess.run([exe], capture_output=True, text=True, timeout=600, env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"))
        print(r.stdout.strip().splitlines()[-1] if r.stdout.strip() else "(no output)")
        for line in r.stdout.splitlines():
            if line.startswith("FAIL"):
                print(line)
        if r.returncode:
            print(r.stderr[-3000:])
            fails += 1
        # the fixtures, every way of feeding them
        for name, want in FIXTURES.items():
            path = os.path.join(FIX, name)
            outs = []
            for chunk in (0, 1, 3, 7, 1024):
                rc, out, err = run_scan(exe, path, chunk)
                if rc:
                    print("FAIL scan %s chunk %d crashed\n%s" % (name, chunk, err[-2000:]))
                    fails += 1
                outs.append(out)
            if len(set(outs)) != 1:
                print("FAIL scan %s: different stories when fed in pieces" % name)
                fails += 1
            items, verdict, bad = parse(outs[0])
            if want is None:
                if verdict != -1 or items:
                    print("FAIL scan %s: want not a feed, got verdict %s, %d items" % (name, verdict, len(items)))
                    fails += 1
                continue
            if bad or verdict != 0 or items != want:
                print("FAIL scan %s:\n  got  %r (verdict %s)\n  want %r" % (name, items, verdict, want))
                fails += 1
        print("ok   scan: %d fixtures, 5 ways each" % len(FIXTURES) if not fails else "scan done")
        # hostile input
        files, expect = hostile_files(tmp)
        for name, path in files.items():
            for chunk in (0, 4096):
                rc, out, err = run_scan(exe, path, chunk)
                if rc:
                    print("FAIL hostile %s chunk %d: rc %d\n%s" % (name, chunk, rc, err[-2000:]))
                    fails += 1
                    continue
                items, verdict, bad = parse(out)
                if bad:
                    print("FAIL hostile %s: a non-ASCII byte reached a story" % name)
                    fails += 1
                want = expect.get(name)
                if name == "many.xml" and len(items) != 20:
                    print("FAIL hostile many.xml: %d items, want the scan to stop at 20" % len(items))
                    fails += 1
                if name == "huge-item.xml" and ([i[0] for i in items] != ["Huge", "After"] or len(items[0][1]) >= 420):
                    print("FAIL hostile huge-item.xml: %r" % [(i[0], len(i[1])) for i in items])
                    fails += 1
                if want is not None and items != want:
                    print("FAIL hostile %s: got %r want %r" % (name, items, want))
                    fails += 1
        print("ok   hostile: %d inputs" % len(files))
        fails += check_faces()
        themes = [SHELF_THEME] + sorted(glob.glob(os.path.join(APP, "build", "themes", "*.orbtheme")))
        for t in themes:
            if os.path.exists(t):
                fails += check_theme(exe, tmp, t)
        if mutations:
            fails += run_mutations(tmp)
    print("host_news_test: %s" % ("FAILED" if fails else "all passed"))
    return 1 if fails else 0


MUTANTS = [
    ("engine.c", "NE_BACKOFF_MAX : f->backoff_ms * 2)", "NE_BACKOFF_MAX : f->backoff_ms * 3)", "backoff doubling"),
    ("engine.c", "if (f->etag[0]) {", "if (0) {", "ETag sent back"),
    ("engine.c", "if (e->nstage < NE_PER_FEED) e->stage[e->nstage++] = *it;\n    return e->nstage < NE_PER_FEED;", "if (e->nstage < NE_PER_FEED) e->stage[e->nstage++] = *it;\n    return true;", "scan stops at NE_PER_FEED"),
    ("engine.c", "if (NE_STORY(e, i)->hash == h) return;", "if (0) return;", "de-duplication"),
    ("text.c", "(cp >= 0x202A && cp <= 0x202E) ||", "", "bidi overrides dropped"),
    ("text.c", "if (cut) {", "if (0) {", "the last line's ellipsis"),
    ("layout.c", "if (w > NL_MAXW) w = NL_MAXW;", "w += 40;", "lines kept to the chord"),
    ("feed.c", "if (c == '>' && s->klen == 2) { s->mode = M_TEXT;", "if (c == '>' && s->klen >= 1) { s->mode = M_TEXT;", "CDATA end"),
    ("feed.c", "if (s->qchar) { if (c == s->qchar) s->qchar = 0; return; }", "", "quoted attribute"),
]


def run_mutations(tmp):
    bad = 0
    for i, (f, a, b, what) in enumerate(MUTANTS):
        mt = os.path.join(tmp, "m%d" % i)
        os.makedirs(mt)
        exe = build(mt, {f: [(a, b)]})
        caught = exe is None
        if exe:
            r = subprocess.run([exe], capture_output=True, text=True, timeout=600, env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"))
            caught = r.returncode != 0
            if not caught:
                for name, want in FIXTURES.items():
                    rc, out, _ = run_scan(exe, os.path.join(FIX, name), 1)
                    if rc or (want is not None and parse(out)[0] != want):
                        caught = True
                        break
            if not caught:
                files, _ = hostile_files(mt)
                rc, out, _ = run_scan(exe, files["quoted-gt.xml"], 0)
                caught = rc != 0 or parse(out)[0] != [("Quoted", "", 0)]
        print("%s mutant: %s" % ("ok  " if caught else "FAIL", what))
        bad += not caught
    return bad


if __name__ == "__main__":
    sys.exit(main())
