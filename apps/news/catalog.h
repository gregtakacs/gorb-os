/* catalog.h: the feeds the news app can read, built in (docs/news-app.md §2).
 *
 * Every URL is the publisher's own public RSS feed, fetched by the orb itself over HTTPS; no
 * Orb Studio server stands between. Each one was measured from a home connection on
 * 2026-11-28 (the table in docs/news-app.md §2): all answered 200 at this exact URL with no
 * redirect (the SDK's client does not follow one, so a URL must be final), all are RSS 2.0,
 * and every one listed fits the orb's 256 KB body. The Guardian's top-stories feeds (/international,
 * /uk, /us: 358 to 460 KB) do not fit and are left out; its section feeds do.
 *
 * The owner picks publishers and topics (two multi settings, app.json "pubs" and "topics");
 * the app reads every feed below whose publisher AND topic are both picked. The publisher and
 * topic numbers are the settings' choice indices, so they must stay in app.json's order. */
#pragma once
#include <stdint.h>

enum { PUB_BBC, PUB_GUARDIAN, PUB_NPR, PUB_CBC, PUB_ABC, PUB_NASA, PUB_N };
enum { TOP_GENERAL, TOP_WORLD, TOP_SPORT, TOP_SCIENCE, TOP_TECH, TOP_BUSINESS, TOP_SPACE, TOP_N };

typedef struct {
    uint8_t     pub, topic;
    const char *source;        /* the publisher's name, on every story from this feed */
    const char *url;
} news_feed_t;

static const news_feed_t NEWS_FEEDS[] = {
    {PUB_BBC, TOP_GENERAL, "BBC", "https://feeds.bbci.co.uk/news/rss.xml"},
    {PUB_NPR, TOP_GENERAL, "NPR", "https://feeds.npr.org/1001/rss.xml"},
    {PUB_CBC, TOP_GENERAL, "CBC", "https://www.cbc.ca/webfeed/rss/rss-topstories"},
    {PUB_ABC, TOP_GENERAL, "ABC Australia", "https://www.abc.net.au/news/feed/51120/rss.xml"},
    {PUB_BBC, TOP_WORLD, "BBC", "https://feeds.bbci.co.uk/news/world/rss.xml"},
    {PUB_GUARDIAN, TOP_WORLD, "The Guardian", "https://www.theguardian.com/world/rss"},
    {PUB_NPR, TOP_WORLD, "NPR", "https://feeds.npr.org/1004/rss.xml"},
    {PUB_CBC, TOP_WORLD, "CBC", "https://www.cbc.ca/webfeed/rss/rss-world"},
    {PUB_BBC, TOP_SPORT, "BBC Sport", "https://feeds.bbci.co.uk/sport/rss.xml"},
    {PUB_GUARDIAN, TOP_SPORT, "The Guardian", "https://www.theguardian.com/uk/sport/rss"},
    {PUB_NPR, TOP_SPORT, "NPR", "https://feeds.npr.org/1055/rss.xml"},
    {PUB_CBC, TOP_SPORT, "CBC Sports", "https://www.cbc.ca/webfeed/rss/rss-sports"},
    {PUB_ABC, TOP_SPORT, "ABC Sport", "https://www.abc.net.au/news/feed/45924/rss.xml"},
    {PUB_BBC, TOP_SCIENCE, "BBC", "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml"},
    {PUB_GUARDIAN, TOP_SCIENCE, "The Guardian", "https://www.theguardian.com/science/rss"},
    {PUB_NPR, TOP_SCIENCE, "NPR", "https://feeds.npr.org/1007/rss.xml"},
    {PUB_BBC, TOP_TECH, "BBC", "https://feeds.bbci.co.uk/news/technology/rss.xml"},
    {PUB_GUARDIAN, TOP_TECH, "The Guardian", "https://www.theguardian.com/uk/technology/rss"},
    {PUB_NPR, TOP_TECH, "NPR", "https://feeds.npr.org/1019/rss.xml"},
    /* CBC files science under technology: one feed answers both topics (read once) */
    {PUB_CBC, TOP_TECH, "CBC", "https://www.cbc.ca/webfeed/rss/rss-technology"},
    {PUB_BBC, TOP_BUSINESS, "BBC", "https://feeds.bbci.co.uk/news/business/rss.xml"},
    {PUB_GUARDIAN, TOP_BUSINESS, "The Guardian", "https://www.theguardian.com/uk/business/rss"},
    {PUB_NPR, TOP_BUSINESS, "NPR", "https://feeds.npr.org/1006/rss.xml"},
    {PUB_CBC, TOP_BUSINESS, "CBC", "https://www.cbc.ca/webfeed/rss/rss-business"},
    {PUB_NASA, TOP_SPACE, "NASA", "https://www.nasa.gov/news-release/feed/"},
    {PUB_NPR, TOP_SPACE, "NPR", "https://feeds.npr.org/1026/rss.xml"},
};
#define NEWS_FEED_N ((int)(sizeof NEWS_FEEDS / sizeof NEWS_FEEDS[0]))

/* CBC's technology feed also stands for science (Zion's catalogue did the same). */
static inline int news_feed_wanted(int i, uint32_t pubs, uint32_t topics)
{
    const news_feed_t *f = &NEWS_FEEDS[i];
    if (!(pubs >> f->pub & 1u)) return 0;
    if (topics >> f->topic & 1u) return 1;
    return f->pub == PUB_CBC && f->topic == TOP_TECH && (topics >> TOP_SCIENCE & 1u);
}
